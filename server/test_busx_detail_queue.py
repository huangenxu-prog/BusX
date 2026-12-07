import sqlite3
import tempfile
import unittest
from pathlib import Path
from busx_detail_queue import select_batch,run_batch

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.c.executescript("""
        CREATE TABLE realtime_lines(line_id TEXT);
        CREATE TABLE verified_routes(realtime_line_id TEXT);
        CREATE TABLE line_mapping(official_segment_id TEXT,realtime_line_id TEXT,status TEXT);
        CREATE TABLE busx_segments(id TEXT,official_id TEXT);
        CREATE TABLE busx_route_stops(segment_id TEXT);
        INSERT INTO realtime_lines VALUES('a'),('b'),('z'),('bad id'),('old');
        INSERT INTO verified_routes VALUES('old');
        INSERT INTO busx_segments VALUES('s','10');
        INSERT INTO line_mapping VALUES('10','z','candidate');
        """)
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.halt=Path(d.name)/"halt.json"
    def test_priority_and_missing_only(self):
        self.assertEqual(select_batch(self.c,2),(['z','a'],4,1))
        self.c.execute("INSERT INTO verified_routes VALUES('z')")
        self.assertEqual(select_batch(self.c,2),(['a','b'],3,1))
    def test_stops_and_durable_pause(self):
        calls=[]
        def runner(c,ids):
            calls.append(ids)
            return {"updated":0,"cached":0,"stopped":True,"failed_id":ids[0],"error_type":"HTTPError"}
        self.assertEqual(run_batch(self.c,self.halt,runner)["status"],"stopped")
        self.assertTrue(self.halt.exists())
        self.assertEqual(run_batch(self.c,self.halt,runner)["status"],"paused_for_review")
        self.assertEqual(len(calls),1)
    def test_completed_batch_progress(self):
        def runner(c,ids):
            c.executemany("INSERT INTO verified_routes VALUES(?)",[(x,) for x in ids])
            return {"updated":len(ids),"cached":0,"stopped":False}
        out=run_batch(self.c,self.halt,runner)
        self.assertEqual(out["remaining"],1)
        self.assertFalse(self.halt.exists())
        self.assertEqual(run_batch(self.c,self.halt,runner)["status"],"invalid_ids_require_review")
