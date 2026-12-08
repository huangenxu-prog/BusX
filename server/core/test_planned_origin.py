import datetime as dt
import sqlite3
import unittest
from planned_origin import PlannedOrigins,SEMANTICS
from app_reference import ZONE

KEY=("2026seg",1,"2026a")
def data():
    return {"schema":1,"publication":"disabled","source_semantics":SEMANTICS,
            "window_start":"2026-11-29","window_end":"2026-12-05","directions":1,
            "schedules":{"2026seg":{"official_segment_id":"seg","origin_station_id":"2026a",
              "destination_station_id":"2026b","stations":["2026a","2026b"],
              "dates":{"2026-12-04":["06:00:00","07:00:00"],"2026-12-05":["08:00:00"]}}}}
class TestPlans(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.c.executescript("""CREATE TABLE busx_segments(id,official_id);
            CREATE TABLE busx_stations(id,official_id);
            CREATE TABLE busx_route_stops(segment_id,position,station_id);
            INSERT INTO busx_segments VALUES('2026seg','seg');
            INSERT INTO busx_stations VALUES('2026a','a'),('2026b','b');
            INSERT INTO busx_route_stops VALUES('2026seg',1,'2026a'),('2026seg',2,'2026b');""")
        self.plans=PlannedOrigins(data())
    def get(self,day=8,key=KEY):
        return self.plans.references(self.c,[key],dt.datetime(2026,12,day,9,tzinfo=ZONE))
    def test_same_class_and_source(self):
        r=self.get()[KEY]
        self.assertEqual(r["source_date"],"2026-12-04")
        self.assertEqual(r["departure_clocks"],["06:00","07:00"])
        self.assertFalse(r["is_realtime"])
        self.assertEqual(r["source_semantics"],SEMANTICS)
        self.assertNotIn("observed_at",r["samples"][0])
    def test_legacy_yesterday_excluded(self):
        self.assertEqual(self.get(6)[KEY]["source_date"],"2026-12-04")
        self.assertEqual(self.get(5),{})
    def test_expiry(self):
        self.assertEqual(self.get(13),{})
    def test_wrong_station_or_position(self):
        self.assertEqual(self.get(key=("2026seg",1,"2026b")),{})
        self.assertEqual(self.get(key=("2026seg",2,"2026b")),{})
    def test_changed_sequence(self):
        self.c.execute("UPDATE busx_route_stops SET station_id='2026a' WHERE position=2")
        self.assertEqual(self.get(),{})
    def test_retired(self):
        self.c.executescript("CREATE TABLE busx_retired_segments(id);INSERT INTO busx_retired_segments VALUES('2026seg');")
        self.assertEqual(self.get(),{})
    def test_duplicate_segment(self):
        self.c.execute("INSERT INTO busx_segments VALUES('2026other','seg')")
        self.assertEqual(self.get(),{})
    def test_bad_clock(self):
        d=data();d["schedules"]["2026seg"]["dates"]["2026-12-04"]=["25:00:00"]
        with self.assertRaises(ValueError):PlannedOrigins(d)
if __name__=="__main__":unittest.main()
