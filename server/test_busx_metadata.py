import json
import unittest
from busx_api import dispatch, operating_metadata
from busx_govern import govern
from test_busx_govern import catalog
from test_busx_arrivals import SOURCE, SEG, A

class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.c=catalog()
        self.addCleanup(self.c.close)
        self.c.execute("ALTER TABLE busx_lines ADD COLUMN status TEXT DEFAULT 'candidate'")
        self.c.execute("UPDATE busx_segments SET start_name='甲',end_name='乙'")
        self.c.execute("CREATE TABLE official_lines(segment_id TEXT,payload TEXT)")
        self.c.commit()
    def official(self,**extra):
        d=dict(line_up="乙-甲",line_down="甲-乙",up_start_time="05:30",up_end_time="22:00",
               down_start_time="06:30",down_end_time="18:00",fares="2.00",line_type="1")
        d.update(extra)
        self.c.execute("INSERT INTO official_lines VALUES('10',?)",(json.dumps(d),))
        self.c.commit()
    def source(self,**extra):
        d=json.loads(self.c.execute("SELECT payload FROM verified_routes WHERE realtime_line_id=?",(SOURCE,)).fetchone()[0])
        d["line"].update(extra)
        self.c.execute("UPDATE verified_routes SET payload=?",(json.dumps(d),))
        self.c.commit()
        govern(self.c,True)
    def test_official_direction_uses_endpoints(self):
        self.official()
        d=operating_metadata(self.c,SEG)
        self.assertEqual((d["first_time"],d["last_time"],d["fare"]),("06:30","18:00","2"))
        self.assertIsNone(d["direction"])
    def test_official_conflict_is_unknown(self):
        self.official()
        self.official(down_start_time="07:00",fares="999")
        d=operating_metadata(self.c,SEG)
        self.assertIsNone(d["first_time"])
        self.assertIsNone(d["fare"])
        self.assertEqual(d["last_time"],"18:00")
    def test_source_priority_and_endpoint_response(self):
        self.official()
        self.source(firstTime="06:20",lastTime="18:10",price="1",direction=1)
        d=dispatch(self.c,"/v1/segments/"+SEG,{})[1]["segment"]
        self.assertEqual((d["first_time"],d["last_time"],d["fare"]),("06:20","18:10","1"))
        self.assertEqual(d["operating_sources"]["fare"],"matched_source_snapshot")
        self.assertEqual(d["operating_status"],"snapshot_only")
        self.assertIsNone(d["reverse_segment_id"])
        routes=dispatch(self.c,"/v1/stations/"+A+"/routes",{})[1]["items"]
        self.assertEqual(routes[0]["first_time"],"06:20")
    def test_stale_sequence_blocks_metadata(self):
        self.source(firstTime="06:20",price="1")
        self.c.execute("DELETE FROM busx_route_stops WHERE position=2")
        self.c.commit()
        self.assertIsNone(operating_metadata(self.c,SEG)["first_time"])
    def test_unknown_invalid_and_sentinel(self):
        self.official(down_start_time="00:00",down_end_time="25:00",fares="999")
        d=operating_metadata(self.c,SEG)
        self.assertEqual((d["first_time"],d["last_time"],d["fare"]),(None,None,None))
    def test_reverse_requires_reciprocal_source(self):
        self.source(firstTime="06:20")
        code,d=dispatch(self.c,"/v1/lines/20261",{})
        self.assertEqual(code,200)
        self.assertIsNone(d["segments"][0]["reverse_segment_id"])

class ClientContractTests(unittest.TestCase):
    def setUp(self):
        self.c=catalog()
        self.addCleanup(self.c.close)
        self.c.execute("ALTER TABLE busx_lines ADD COLUMN status TEXT DEFAULT 'candidate'")
        self.c.execute("UPDATE busx_segments SET start_name='甲',end_name='乙'")
        self.c.commit()
        govern(self.c,True)
    def test_catalog_has_grouped_segments_and_station_metadata(self):
        code,d=dispatch(self.c,"/v1/lines",{"q":["D1001"],"include_segments":["1"]})
        self.assertEqual(code,200)
        self.assertEqual(d["items"][0]["segments"][0]["id"],SEG)
        self.assertEqual(d["items"][0]["segments"][0]["station_count"],2)
        code,d=dispatch(self.c,"/v1/segments/"+SEG,{})
        self.assertEqual(d["segment"]["line_name"],"D1001")
        self.assertEqual(d["segment"]["legacy_source_id"],SOURCE)
        code,d=dispatch(self.c,"/v1/stations/"+A+"/routes",{})
        self.assertEqual(d["station"]["id"],A)
        self.assertEqual(d["items"][0]["line_id"],"20261")
    def test_legacy_resolution_requires_current_sequence(self):
        self.assertEqual(dispatch(self.c,"/v1/segments/resolve",{"source_id":[SOURCE]}),
                         (200,{"segment_id":SEG}))
        self.c.execute("DELETE FROM busx_route_stops WHERE position=2")
        self.assertEqual(dispatch(self.c,"/v1/segments/resolve",{"source_id":[SOURCE]})[0],404)
    def test_guarded_single_wrong_station_never_calls_source(self):
        class Cache:
            def get(self,*args): raise AssertionError("unexpected source request")
        code,d=dispatch(self.c,"/v1/segments/"+SEG+"/arrivals",
                        {"position":["1"],"station_id":["2026102"]},arrival_cache=Cache())
        self.assertEqual(code,200)
        self.assertEqual(d,{"status":"target_changed","arrivals":None,"segment_id":SEG,
                            "position":1,"station_id":"2026102"})
    def test_guarded_batch_excludes_wrong_station(self):
        class Cache:
            def batch(self,c,keys):
                if keys!=[(SEG,1)]: raise AssertionError(keys)
                return [{"segment_id":SEG,"position":1,"status":"empty","arrivals":[]}]
        code,d=dispatch(self.c,"/v1/arrivals/batch",{"target":[SEG+",1,2026102",SEG+",1,"+A]},
                        arrival_cache=Cache())
        self.assertEqual(code,200)
        self.assertEqual([(r["station_id"],r["status"]) for r in d["items"]],
                         [("2026102","target_changed"),(A,"empty")])
    def test_unguarded_legacy_contract_is_retained(self):
        code,d=dispatch(self.c,"/v1/arrivals/batch",{"target":[SEG+",1"]})
        self.assertEqual(code,200)
        self.assertEqual(d["items"],[{"segment_id":SEG,"position":1,
                                      "status":"not_verified","arrivals":None}])

if __name__=="__main__":
    unittest.main()
