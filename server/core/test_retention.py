import datetime as dt
import sqlite3
import unittest
from collect_events import save,load
from retention import prune,managed

class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.c.executescript("""CREATE TABLE events(id TEXT PRIMARY KEY,event_time TEXT);
        CREATE TABLE collector_state(key TEXT PRIMARY KEY,value TEXT);
        INSERT INTO events VALUES('old','2026-11-29 23:59:59'),('edge','2026-11-30 00:00:00'),('today','2026-12-06 08:00:00');""")
        self.today=dt.date(2026,12,6)
    def test_preview_and_apply(self):
        with self.c:save(self.c,"last_sweep",{"cutoff":"2026-11-30"})
        self.assertEqual(prune(self.c,self.today)["expired_rows"],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM events").fetchone()[0],3)
        self.assertEqual(prune(self.c,self.today,True)["deleted_rows"],1)
        self.assertEqual(self.c.execute("SELECT id FROM events ORDER BY id").fetchall(),[("edge",),("today",)])
        self.assertEqual(prune(self.c,self.today,True)["deleted_rows"],0)
    def test_older_sweep_defers(self):
        with self.c:save(self.c,"active",{"cutoff":"2026-11-29","page":2030})
        result=prune(self.c,self.today,True)
        self.assertFalse(result["applied"])
        self.assertEqual(result["deferred_reason"],"older_sweep_active")
        self.assertEqual(load(self.c,"active")["page"],2030)
        self.assertEqual(self.c.execute("SELECT count(*) FROM events").fetchone()[0],3)
    def test_missing_state_defers(self):
        self.assertEqual(prune(self.c,self.today,True)["deferred_reason"],"collector_state_missing")
    def test_conflict_evidence_retention(self):
        self.c.executescript("""CREATE TABLE event_conflicts(id TEXT,payload TEXT,event_time TEXT,PRIMARY KEY(id,payload));
        INSERT INTO event_conflicts VALUES('old','a','2026-11-29 23:59:59'),('edge','b','2026-11-29 23:59:59'),
        ('mixed','a','2026-11-29 23:59:59'),('mixed','b','2026-11-30 01:00:00');""")
        with self.c:save(self.c,"last_sweep",{"cutoff":"2026-11-30"})
        r=prune(self.c,self.today,True)
        self.assertEqual(r["deleted_conflict_variants"],1)
        self.assertEqual(self.c.execute("SELECT id FROM event_conflicts ORDER BY id").fetchall(),[("edge",),("mixed",),("mixed",)])
if __name__=="__main__":unittest.main()
