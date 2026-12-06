import sqlite3
import unittest
from collect_events import sweep, parse, load


def event(i, stamp):
    return dict(rokey=str(i),line_id="10",station_id="s",
                leave_stationtime=stamp,unique_vehicle="v",
                up_downgoing="1",leave_uniquelogo="2")


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.executescript("""
          CREATE TABLE events(id TEXT PRIMARY KEY,line_id TEXT,station TEXT,
            event_time TEXT,vehicle TEXT,direction TEXT,event_type TEXT);
          CREATE TABLE collector_state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        """)
        self.addCleanup(self.db.close)
        self.pages={1:[event(100,"2026-12-06 06:00:00")],
                    2:[event(99,"2026-12-05 20:00:00")]}
        for i in range(3,8):
            self.pages[i]=[event(101-i,"2026-12-03 12:00:00")]

    def run_sweep(self,limit=None):
        return sweep(self.db,self.pages.__getitem__,"2026-12-04",
                     sleep=lambda _:None,max_pages=limit)

    def test_checkpoint_resume_and_no_duplicates(self):
        self.assertEqual(self.run_sweep(2)["page"],2)
        self.assertEqual(load(self.db,"active")["page"],2)
        result=self.run_sweep()
        self.assertEqual(result["reason"],"date_boundary")
        self.assertIsNone(load(self.db,"active"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],2)
        self.assertEqual(self.run_sweep()["status"],"unchanged_head")

    def test_shifted_head_restarts_and_deduplicates(self):
        self.run_sweep(2)
        self.pages[1]=[event(101,"2026-12-06 07:00:00")]
        self.pages[2]=[event(100,"2026-12-06 06:00:00")]
        self.pages[3]=[event(99,"2026-12-05 20:00:00")]
        out=self.run_sweep(3)
        self.assertEqual(out["page"],3)
        self.assertEqual(out["inserted"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],3)

    def test_failed_page_retains_checkpoint(self):
        self.run_sweep(2)
        def fetch(page):
            if page==3:raise RuntimeError("upstream error")
            return self.pages[page]
        with self.assertRaises(RuntimeError):
            sweep(self.db,fetch,"2026-12-04",sleep=lambda _:None)
        self.assertEqual(load(self.db,"active")["page"],2)
        self.assertIsNone(load(self.db,"last_sweep"))

    def test_incremental_overlap(self):
        self.run_sweep()
        self.pages={1:[event(101,"2026-12-06 07:00:00")],
                    2:[event(100,"2026-12-06 06:00:00")],
                    3:[event(99,"2026-12-05 20:00:00")]}
        for i in range(4,9):
            self.pages[i]=[event(100-i,"2026-12-05 19:00:00")]
        out=self.run_sweep()
        self.assertEqual(out["reason"],"prior_head_overlap")
        self.assertEqual(out["page"],7)

    def test_empty_or_out_of_order_not_success(self):
        self.run_sweep(2)
        self.pages[3]=[]
        with self.assertRaises(RuntimeError):self.run_sweep()
        self.pages[3]=[event(88,"2026-12-06 08:00:00")]
        with self.assertRaises(RuntimeError):self.run_sweep()
        self.assertEqual(load(self.db,"active")["page"],2)

    def test_reject_duplicate_ids_and_missing_identity(self):
        row=event(1,"2026-12-06 06:00:00")
        with self.assertRaises(ValueError):parse([row,row])
        with self.assertRaises(ValueError):parse([dict(row,rokey="")])
        with self.assertRaises(ValueError):parse([dict(row,leave_stationtime="not a time")])


if __name__ == "__main__":
    unittest.main()
