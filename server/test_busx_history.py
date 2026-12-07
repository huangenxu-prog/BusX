import sqlite3
import tempfile
import unittest
from pathlib import Path
from busx_history import HistoryArchive
from busx_arrivals import ArrivalCache
from busx_live import LiveCache
from test_busx_arrivals import response, SOURCE
from test_busx_live import detail, EXPECTED, SOURCE as LIVE_SOURCE

class ArchiveTests(unittest.TestCase):
    def test_archive_only_fresh_success_and_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'history.db'
            archive=HistoryArchive(path)
            target={'line_id':SOURCE,'target_order':1,'station_id':'a'}
            calls=[]
            def get(t):
                calls.append(t)
                return response()
            cache=ArrivalCache(get,lambda:0,lambda:1000,archive=archive)
            self.assertEqual(cache.get_target(target)['status'],'predicted')
            cache.get_target(target)
            self.assertEqual(len(calls),1)
            live=LiveCache(lambda _:detail(),lambda:0,lambda:1000,archive=archive)
            self.assertEqual(live.get(LIVE_SOURCE,EXPECTED)['status'],'fresh')
            live.get(LIVE_SOURCE,EXPECTED)
            bad=LiveCache(lambda _:detail(),lambda:0,lambda:1000,archive=archive)
            self.assertEqual(bad.get('wrong',EXPECTED)['status'],'unavailable')
            archive.queue.join()
            with sqlite3.connect(path) as c:
                rows=c.execute('SELECT kind,source_line,observed_epoch,payload FROM upstream_snapshots ORDER BY kind').fetchall()
            self.assertEqual(len(rows),2)
            self.assertEqual([r[0] for r in rows],['position','prediction'])
            self.assertEqual([r[2] for r in rows],[1000,1000])
            self.assertIn('arrival_epoch',rows[1][3])
            self.assertNotIn('arrival_epoch',rows[0][3])
    def test_submission_error_does_not_break_live(self):
        class Bad:
            def submit(self,*a):raise RuntimeError('unavailable')
        cache=ArrivalCache(lambda _:response(),lambda:0,lambda:1000,archive=Bad())
        self.assertEqual(cache.get_target({'line_id':SOURCE,'target_order':1,'station_id':'a'})['status'],'predicted')
