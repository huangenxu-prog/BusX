import json
import tempfile
import unittest
from pathlib import Path
from test_busx_govern import catalog
from busx_catalogue_cycle import cycle
from test_busx_arrivals import SEG

class CycleTests(unittest.TestCase):
    def setUp(self):
        self.c=catalog();self.addCleanup(self.c.close)
        self.c.execute('ALTER TABLE busx_segments ADD COLUMN payload TEXT')
        self.c.execute('CREATE TABLE official_lines(segment_id TEXT,payload TEXT)')
        self.c.execute('DELETE FROM busx_route_stops')
        self.c.commit()
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
    def owner(self,lid):
        for rowid,raw in self.c.execute('SELECT rowid,payload FROM official_relations').fetchall():
            d=json.loads(raw);d['line_id']=lid
            self.c.execute('UPDATE official_relations SET payload=? WHERE rowid=?',(json.dumps(d),rowid))
        self.c.commit()
    def test_missing_owner_does_not_publish(self):
        r=cycle(self.c,self.folder,lambda db:{})
        self.assertEqual(r['status'],'no_eligible_changes')
        self.assertFalse((self.folder/'before.sqlite3').exists())
    def test_correct_owner_and_idempotence(self):
        self.owner('1')
        r=cycle(self.c,self.folder,lambda db:{})
        self.assertEqual(r['status'],'applied')
        self.assertEqual(r['added_stops'],2)
        self.assertTrue((self.folder/'before.sqlite3').exists())
        r=cycle(self.c,self.folder,lambda db:{})
        self.assertEqual(r['status'],'no_eligible_changes')
    def test_conflicting_owner_does_not_publish(self):
        self.owner('2')
        r=cycle(self.c,self.folder,lambda db:{})
        self.assertEqual(r['status'],'no_eligible_changes')
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM busx_route_stops').fetchone()[0],0)

    def test_mapping_conflict_isolated_without_live_write(self):
        self.owner('1')
        def check(db):
            count=db.execute('SELECT COUNT(*) FROM busx_route_stops').fetchone()[0]
            return {} if count else {'existing':['original']}
        r=cycle(self.c,self.folder,check)
        self.assertEqual(r['status'],'no_safe_changes')
        self.assertTrue(r['full_preview_mapping_conflict'])
        self.assertEqual(r['conflict_skipped'],1)
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM busx_route_stops').fetchone()[0],0)
        self.assertFalse((self.folder/'before.sqlite3').exists())
        report=json.loads((self.folder/'preview.json').read_text())
        self.assertEqual(report['status'],'conflicted_preview_only')
        self.assertEqual(len(report['conflicts']),1)

    def test_full_preview_conflict_safe_existing_repair(self):
        self.owner('1')
        from busx_catalogue_preview import apply_preview
        def preview_with_extra_conflict(db,check):
            apply_preview(db,check)
            raise ValueError('historical mapping regression')
        r=cycle(self.c,self.folder,lambda db:{},preview_fn=preview_with_extra_conflict)
        self.assertEqual(r['status'],'applied')
        self.assertTrue(r['full_preview_mapping_conflict'])
        self.assertEqual(r['added_stops'],2)
