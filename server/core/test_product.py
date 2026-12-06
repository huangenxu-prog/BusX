import unittest,tempfile
from pathlib import Path
from catalog import connect,publish_samples
from product import init,set_service,register_target,record_attempt,list_targets,direction_detail,expired_samples

class ProductTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c=connect(Path(self.tmp.name)/"db")
        init(self.c)
        self.c.execute("INSERT INTO routes VALUES('r','61路')")
        self.c.execute("INSERT INTO directions VALUES('d','r','甲','乙')")
    def tearDown(self):self.c.close();self.tmp.cleanup()
    def test_static_data(self):
        self.c.executemany("INSERT INTO platforms VALUES(?,?,?,?)",[("p1","甲",30,120),("p2","乙",30.01,120.01)])
        self.c.executemany("INSERT INTO direction_stops VALUES('d',?,?)",[(1,"p1"),(2,"p2")])
        set_service(self.c,"d","06:00","20:00","2元","fixture","2026-12-06")
        d=direction_detail(self.c,"d")
        self.assertEqual(d["station_status"],"complete")
        self.assertEqual(d["first_departure"],"06:00")
        self.assertEqual(d["stops"][1]["longitude"],120.01)
    def test_no_inferred_first_last(self):
        publish_samples(self.c,"d","2026-12-04",["09:00"],{"fixture":True})
        self.assertIsNone(direction_detail(self.c,"d")["first_departure"])
    def test_ledger_preserves_last_observed(self):
        register_target(self.c,"chelaile","001","61","甲","乙")
        record_attempt(self.c,"chelaile","001","gps","observed","2026-12-06T08:00:00+08:00")
        record_attempt(self.c,"chelaile","001","gps","empty","2026-12-06T09:00:00+08:00")
        register_target(self.c,"chelaile","001","61路","甲","乙")
        r=list_targets(self.c)[0]
        self.assertEqual(r["gps_attempts"],2)
        self.assertEqual(r["gps_status"],"empty")
        self.assertEqual(r["last_gps_seen_at"],"2026-12-06T00:00:00+00:00")
    def test_directions_separate(self):
        register_target(self.c,"chelaile","001","61","甲","乙")
        register_target(self.c,"chelaile","002","61","乙","甲")
        self.assertEqual(len(list_targets(self.c)),2)
    def test_retention_preview(self):
        publish_samples(self.c,"d","2026-10-01",["08:00"],{"fixture":True})
        publish_samples(self.c,"d","2026-12-01",["08:00"],{"fixture":True})
        self.assertEqual(expired_samples(self.c,"2026-12-06")["expired_rows"],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM departure_samples").fetchone()[0],2)
        expired_samples(self.c,"2026-12-06",apply=True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM departure_samples").fetchone()[0],1)
if __name__=="__main__":unittest.main()
