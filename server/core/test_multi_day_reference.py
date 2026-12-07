import datetime as dt
import json
import unittest
from zoneinfo import ZoneInfo
from business_snapshot import SCHEMA
from app_reference import target_reference
import sqlite3

class MultiDayTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.addCleanup(self.c.close)
        self.c.executescript(SCHEMA)
        self.c.executemany('INSERT INTO metadata VALUES(?,?)',[(k,json.dumps(v)) for k,v in {
            'status':'candidate_only','publication':'disabled','start':'2026-12-01','end_exclusive':'2026-12-08'}.items()])
        self.c.execute("INSERT INTO directions VALUES('d','l','60','A','B','1','candidate')")
        self.c.executemany("INSERT INTO stops VALUES('d',?,?,?,?)",[(1,'ea','pa','A'),(2,'eb','pb','B')])
        self.index={'s':('d',{1:'a',2:'b'})}
        self.now=dt.datetime(2026,12,7,17,43,tzinfo=ZoneInfo('Asia/Shanghai'))
    def add(self,day,clock,pos=2):
        stamp=day+'T'+clock
        jid=stamp+str(pos)
        self.c.execute('INSERT INTO journeys VALUES(?,?,?,?)',(jid,'d',day,stamp))
        self.c.execute('INSERT INTO observations VALUES(?,?,?,?)',(jid,pos,stamp,'2' if pos==1 else '1'))
    def get(self,pos=2,full=False):
        return target_reference(self.c,self.index,'s',pos,'a' if pos==1 else 'b',self.now,full_day=full,multi_day=True)
    def test_matching_day_preferred_not_union(self):
        self.add('2026-12-06','17:50:00')
        self.add('2026-12-04','17:55:00')
        self.add('2026-12-03','18:00:00')
        r=self.get()
        self.assertEqual(r['source_date'],'2026-12-04')
        self.assertTrue(r['day_type_match'])
        self.assertEqual([s['reference_at'] for s in r['samples']],['2026-12-07T17:55:00'])
    def test_fallback_other_day_and_expired_excluded(self):
        self.add('2026-12-04','12:00:00')
        self.add('2026-12-06','18:00:00')
        r=self.get()
        self.assertEqual(r['source_date'],'2026-12-06')
        self.assertFalse(r['day_type_match'])
        self.assertEqual(r['status'],'candidate_only')
    def test_origin_uses_wider_time_coverage(self):
        self.add('2026-12-04','08:00:00',1)
        self.add('2026-12-03','06:00:00',1)
        self.add('2026-12-03','18:00:00',1)
        self.assertEqual(self.get(1,True)['departure_clocks'],['06:00','18:00'])
    def test_identity_mismatch_and_empty(self):
        self.assertEqual(self.get()['status'],'no_reference')
        self.assertEqual(target_reference(self.c,self.index,'s',2,'wrong',self.now,multi_day=True)['reason'],'target_not_matched')
