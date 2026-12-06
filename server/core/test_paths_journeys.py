import unittest,tempfile,json
from pathlib import Path
from ingest import open_stage,import_snapshot
from catalog import connect
from paths import paths,bind_platform
from journeys import observed_candidates

class PathsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c=open_stage(Path(self.tmp.name)/"stage.db")
    def tearDown(self):
        self.c.close();self.tmp.cleanup()
    def load(self,rows):
        import_snapshot(self.c,"relations",json.dumps(rows,ensure_ascii=False).encode())
    def row(self,n,s,label,seg="S"):
        return dict(line_id="1",segmentid=seg,station_number=str(n),station_dual_order=s,station_name=label)
    def test_conflicting_position(self):
        self.load([self.row(1,"a","甲"),self.row(2,"b","乙"),self.row(2,"c","乙")])
        self.assertEqual(paths(self.c,"1","甲","乙"),[])
    def test_distinct_platforms_and_reverse(self):
        self.load([self.row(1,"a","甲"),self.row(2,"b","乙"),
                   self.row(1,"c","乙","R"),self.row(2,"d","甲","R")])
        self.assertEqual(paths(self.c,"1","甲","乙")[0]["stops"][0]["event_station_id"],"a")
        self.assertEqual(paths(self.c,"1","乙","甲")[0]["stops"][0]["event_station_id"],"c")
    def test_physical_mapping_conflict(self):
        c=connect(Path(self.tmp.name)/"catalog.db")
        try:
            c.executemany("INSERT INTO platforms(id,label) VALUES(?,?)",[("A","同名站"),("B","同名站")])
            evidence={"status":"approved","reference":"fixture"}
            bind_platform(c,"chelaile","physical-1","A",evidence)
            bind_platform(c,"chelaile","physical-2","B",evidence)
            with self.assertRaises(ValueError):bind_platform(c,"chelaile","physical-1","B",evidence)
        finally:c.close()

def event(s,k,m,v="V"):
    return (v,"1",s,k,"2026-12-04 08:"+m+":00")

class JourneyTests(unittest.TestCase):
    def test_complete(self):
        e=[event("a","2","00"),event("b","1","10"),event("c","1","20")]
        self.assertEqual(observed_candidates(e,["a","b","c"])[0]["departure"],"08:00")
    def test_missing_intermediate(self):
        self.assertEqual(observed_candidates([event("a","2","00"),event("c","1","20")],["a","b","c"]),[])
    def test_distinct_vehicle(self):
        e=[event("a","2","00"),event("b","1","10"),event("c","1","20","W")]
        self.assertEqual(observed_candidates(e,["a","b","c"]),[])
    def test_reset_origin(self):
        e=[event("a","2","00"),event("b","1","10"),event("a","2","15"),event("c","1","20")]
        self.assertEqual(observed_candidates(e,["a","b","c"]),[])
    def test_loop_requires_review(self):
        with self.assertRaises(ValueError):observed_candidates([],["a","b","a"])
if __name__=="__main__":unittest.main()
