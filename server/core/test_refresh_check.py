import datetime as dt
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from refresh_check import decision,inspect

class RefreshTests(unittest.TestCase):
    today=dt.date(2026,12,7)
    def test_yesterday_threshold(self):
        self.assertFalse(decision({"2026-12-06":999},{},self.today)["refresh"])
        self.assertTrue(decision({"2026-12-06":1000},{},self.today)["refresh"])
    def test_older_delta_and_today_exclusion(self):
        self.assertFalse(decision({"2026-12-07":500000,"2026-11-30":500000},{},self.today)["refresh"])
        self.assertTrue(decision({"2026-12-05":6000,"2026-12-04":4000},{},self.today)["refresh"])
    def test_removed_conflict_counts(self):
        self.assertTrue(decision({"2026-12-06":1},{"2026-12-06":1001},self.today)["refresh"])
    def test_read_only_and_snapshot_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);db=p/"events.db";m=p/"maintenance.json";b=p/"latest.json"
            with sqlite3.connect(db) as c:
                c.execute("CREATE TABLE events(id TEXT,event_time TEXT)")
                c.execute("INSERT INTO events VALUES('1','2026-12-06 09:00:00')")
                c.execute("CREATE TABLE event_conflicts(id TEXT)")
                c.execute("INSERT INTO event_conflicts VALUES('1')")
            self.assertEqual(inspect(db,m,b,self.today)["reason"],"no_historical_events")
            with sqlite3.connect(db) as c:c.execute("DELETE FROM event_conflicts")
            self.assertTrue(inspect(db,m,b,self.today)["refresh"])
            m.write_text(json.dumps({"analysis":{"run_id":"one","observed_days":[["2026-12-06",1]]}}))
            b.write_text(json.dumps({"run_id":"two"}))
            self.assertEqual(inspect(db,m,b,self.today)["reason"],"snapshot_run_mismatch")
            b.write_text(json.dumps({"run_id":"one"}))
            self.assertFalse(inspect(db,m,b,self.today)["refresh"])
            with sqlite3.connect(db) as c:self.assertEqual(c.execute("SELECT count(*) FROM events").fetchone()[0],1)
if __name__=="__main__":unittest.main()
