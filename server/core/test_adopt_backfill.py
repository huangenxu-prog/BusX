import sqlite3
import unittest
from adopt_backfill import adopt
from collect_events import parse,load,sweep


class AdoptionTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE events(id TEXT PRIMARY KEY,line_id TEXT,station TEXT,event_time TEXT,
          vehicle TEXT,direction TEXT,event_type TEXT);
        CREATE TABLE collector_state(key TEXT PRIMARY KEY,value TEXT);
        """)
        self.pages={}
        for p in range(1,11):
            self.pages[p]=[dict(rokey=str(p*100+i),line_id="10",station_id="s",
                leave_stationtime=("2026-12-05" if p<=5 else "2026-12-04")+" %02d:00:00"%(24-p),
                unique_vehicle="v",up_downgoing="1",leave_uniquelogo="2") for i in range(100)]
        for p in range(1,5):
            self.db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?)",parse(self.pages[p]))
        self.db.commit()

    def test_handoff_and_resume(self):
        result=adopt(self.db,self.pages.__getitem__,4,"2026-12-05",sleep=lambda _:None)
        self.assertEqual(result["page"],4)
        self.assertEqual(load(self.db,"active")["page"],4)
        out=sweep(self.db,self.pages.__getitem__,"2026-12-05",sleep=lambda _:None)
        self.assertEqual(out["reason"],"date_boundary")
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],500)

    def test_mismatch_never_skips_pages(self):
        self.pages[4][0]["rokey"]="shifted"
        with self.assertRaises(ValueError):
            adopt(self.db,self.pages.__getitem__,4,"2026-12-05",sleep=lambda _:None)
        self.assertIsNone(load(self.db,"active"))

    def test_existing_checkpoint_not_replaced(self):
        adopt(self.db,self.pages.__getitem__,4,"2026-12-05",sleep=lambda _:None)
        with self.assertRaises(ValueError):
            adopt(self.db,self.pages.__getitem__,3,"2026-12-05",sleep=lambda _:None)
        self.assertEqual(load(self.db,"active")["page"],4)


if __name__=="__main__":unittest.main()
