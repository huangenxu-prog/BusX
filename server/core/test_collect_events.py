import sqlite3
import unittest
from collect_events import sweep, parse, load
from event_conflicts import filter_for_analysis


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

    def test_accept_duplicate_ids_and_reject_missing_identity(self):
        row=event(1,"2026-12-06 06:00:00")
        self.assertEqual(len(parse([row,row])),2)
        with self.assertRaises(ValueError):parse([dict(row,rokey="")])
        with self.assertRaises(ValueError):parse([dict(row,leave_stationtime="not a time")])

    def test_identical_duplicates_preserve_progress(self):
        self.pages[1]*=2
        out=self.run_sweep(2)
        self.assertEqual(out["inserted"],2)
        self.assertEqual(load(self.db,"active")["page"],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM event_conflicts").fetchone()[0],0)
        self.assertEqual(self.run_sweep()["reason"],"date_boundary")

    def test_conflicting_same_page_quarantined_and_other_rows_continue(self):
        row=self.pages[1][0]
        self.pages[1]=[row,dict(row,station_id="different"),event(101,"2026-12-06 05:00:00")]
        self.assertEqual(self.run_sweep(2)["inserted"],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM event_conflicts").fetchone()[0],2)
        self.assertIsNone(self.db.execute("SELECT id FROM events WHERE id='100'").fetchone())
        self.assertEqual(load(self.db,"active")["page"],2)

    def test_cross_page_conflict_preserves_original_but_excludes_from_analysis(self):
        self.pages[2]=[dict(self.pages[1][0],station_id="other"),event(99,"2026-12-05 20:00:00")]
        self.run_sweep(2)
        self.assertEqual(self.db.execute("SELECT station FROM events WHERE id='100'").fetchone(),("s",))
        self.assertEqual(self.db.execute("SELECT count(*) FROM event_conflicts").fetchone()[0],2)
        filter_for_analysis(self.db)
        self.assertEqual(self.db.execute("SELECT id FROM events").fetchall(),[("99",)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM main.events").fetchone()[0],2)

    def test_boundary_overlap_continues_and_keeps_evidence(self):
        self.run_sweep(2)
        self.pages[3]=[event(98,"2026-12-05 20:01:00"),event(97,"2026-12-05 19:59:00")]
        calls=[]
        def fetch(page):
            calls.append(page)
            return self.pages[page]
        out=sweep(self.db,fetch,"2026-12-04",sleep=lambda _:None,max_pages=1)
        self.assertEqual(calls,[1,2,3,3])
        self.assertEqual(out["page"],3)
        self.assertEqual(out["boundary_anomalies"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],4)
        self.pages[8]=[event(93,"2026-12-03 11:00:00")]
        result=self.run_sweep()
        self.assertEqual(result["boundary_anomalies"],1)
        self.assertEqual(result["coverage"],"unverified")
        self.assertEqual(self.run_sweep(1)["status"],"checkpointed")

    def test_boundary_retry_recovers_without_full_restart(self):
        self.run_sweep(2)
        calls=[]
        def fetch(page):
            calls.append(page)
            if page==3 and calls.count(3)==1:return [event(88,"2026-12-06 08:00:00")]
            return self.pages[page]
        out=sweep(self.db,fetch,"2026-12-04",sleep=lambda _:None,max_pages=1)
        self.assertEqual(calls,[1,2,3,3])
        self.assertEqual(out["page"],3)
        self.assertEqual(out["boundary_anomalies"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE id='88'").fetchone()[0],1)

    def test_persistent_reversal_retains_checkpoint_and_data(self):
        self.run_sweep(2)
        self.pages[3]=[event(88,"2026-12-06 08:00:00")]
        with self.assertRaisesRegex(RuntimeError,"boundary reversed"):
            self.run_sweep()
        self.assertEqual(load(self.db,"active")["page"],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE id='88'").fetchone()[0],1)
        self.assertIsNone(load(self.db,"last_sweep"))

if __name__ == "__main__":
    unittest.main()
