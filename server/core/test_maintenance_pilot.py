import datetime as dt
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from maintenance_pilot import pilot,retention_preview


class MaintenancePilotTests(unittest.TestCase):
    def test_merge_analysis_without_publication_or_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/"legacy"
            src.mkdir()
            (src/"lines_clean.json").write_text(json.dumps([
                dict(line_id="1",line_name="1路",line_up="甲-乙")]))
            (src/"relations_clean.json").write_text(json.dumps([
                dict(line_id="1",segmentid="s",station_number=str(i),
                     station_dual_order=station,station_name=name,station_id=station)
                for i,station,name in [(1,"a","甲"),(2,"b","乙")]]))
            for filename,rows in [
                ("city_events.db",[("1","1","a","2026-12-04 08:00:00","v","1","2")]),
                ("city_events_backfill.db",[
                    ("1","1","a","2026-12-04 08:00:00","v","1","2"),
                    ("2","1","b","2026-12-04 08:20:00","v","1","1"),
                    ("3","1","a","2026-12-06 08:00:00","v","1","2")])
            ]:
                with sqlite3.connect(src/filename) as db:
                    db.execute("CREATE TABLE events(id TEXT PRIMARY KEY,line_id TEXT,station TEXT,event_time TEXT,vehicle TEXT,direction TEXT,event_type TEXT)")
                    db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?)",rows)
            work=root/"pilot"
            report=pilot(src,work,dt.date(2026,12,6))
            self.assertEqual(report["status"],"pilot_complete_candidate_only")
            self.assertEqual(report["analysis"]["observed_event_bounds"][2],3)
            self.assertEqual(report["analysis"]["start"],report["seed"]["start"])
            self.assertEqual(report["analysis"]["end_exclusive"],report["seed"]["end_exclusive"])
            self.assertFalse(report["current_day_complete"])
            self.assertNotIn("2026-11-29",report["missing_completed_days"])
            self.assertEqual(report["retention"]["total_rows"],3)
            self.assertFalse(report["retention"]["applied"])
            self.assertEqual(report["publication"],"disabled")
            self.assertIn("2026-12-05",report["missing_completed_days"])
            self.assertTrue((work/"pilot.json").is_file())
            self.assertTrue((work/"analysis"/report["analysis"]["run_id"]/"recovery.json").is_file())
            with sqlite3.connect(src/"city_events_backfill.db") as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],3)

    def test_expired_rows_only_previewed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"events.db"
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE events(event_time TEXT)")
                db.executemany("INSERT INTO events VALUES(?)",[("2026-11-29 12:00:00",),("2026-11-30 00:00:00",)])
            plan=retention_preview(path,dt.date(2026,12,6))
            self.assertEqual(plan["expired_rows"],1)
            self.assertFalse(plan["applied"])
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],2)


if __name__=="__main__":
    unittest.main()
