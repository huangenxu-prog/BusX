import sqlite3
import unittest
from test_busx_govern import catalog
from busx_catalogue_preview import apply_preview
from busx_catalogue_apply import replay
from test_busx_arrivals import SEG

class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.c=catalog();self.addCleanup(self.c.close)
        self.c.execute('ALTER TABLE busx_segments ADD COLUMN payload TEXT')
        self.c.execute('CREATE TABLE official_lines(segment_id TEXT,payload TEXT)')
        self.c.execute('DELETE FROM busx_route_stops')
        self.c.commit()
        self.p=sqlite3.connect(':memory:');self.addCleanup(self.p.close)
        self.c.backup(self.p)
        self.report=apply_preview(self.p)
    def test_replay(self):
        r=replay(self.c,self.p,self.report)
        self.assertEqual(r['added_stops'],2)
        self.assertEqual(r['after'],{'confirmed':1})
    def test_stale_evidence(self):
        self.c.execute('DELETE FROM verified_routes')
        self.c.commit()
        with self.assertRaises(ValueError):replay(self.c,self.p,self.report)
        self.assertEqual(self.c.execute('SELECT count(*) FROM busx_route_stops').fetchone()[0],0)
    def test_history_regression_blocks(self):
        def check(c):
            return {} if c.execute('SELECT 1 FROM busx_route_stops').fetchone() else {'old':'mapping'}
        with self.assertRaises(ValueError):replay(self.c,self.p,self.report,check)
        self.assertEqual(self.c.execute('SELECT count(*) FROM busx_route_stops').fetchone()[0],0)
