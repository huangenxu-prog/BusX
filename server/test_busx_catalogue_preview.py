import json
import unittest
from test_busx_govern import catalog
from busx_catalogue_preview import apply_preview,discover
from test_busx_arrivals import SEG

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.c=catalog()
        self.addCleanup(self.c.close)
        self.c.execute("ALTER TABLE busx_segments ADD COLUMN payload TEXT")
        self.c.execute("CREATE TABLE official_lines(segment_id TEXT,payload TEXT)")
        self.c.execute("UPDATE busx_segments SET start_name='甲',end_name='乙'")
        self.c.commit()
    def add_official(self,oid):
        self.c.execute("INSERT INTO official_lines VALUES(?,?)",(oid,json.dumps(dict(id=oid,line_id='1',line_name='D1001',line_up='甲-乙',line_down='乙-甲'))))
        self.c.commit()
    def test_fill_empty_without_rewriting_existing(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.commit()
        r=apply_preview(self.c)
        self.assertEqual(r['changes'][0]['action'],'fill_sequence')
        self.assertEqual(r['added_stops'],2)
        self.assertEqual(r['after'],{'confirmed':1})
    def test_missing_relations_and_duplicate_direction(self):
        self.add_official('11')
        self.assertEqual(discover(self.c)[0]['decision'],'no_official_relations')
        self.c.execute("INSERT INTO official_relations SELECT '11',payload FROM official_relations WHERE segment_id='10'")
        self.c.commit()
        self.assertEqual(discover(self.c)[0]['decision'],'same_direction_exists')
    def test_restore_missing_segment_with_exact_evidence(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.execute("DELETE FROM busx_segments")
        self.c.commit()
        self.add_official('10')
        r=apply_preview(self.c)
        self.assertEqual(r['changes'][0]['action'],'insert_segment')
        self.assertEqual(r['missing_counts'],{'recovered_on_copy':1})
        self.assertEqual(self.c.execute('SELECT id FROM busx_segments').fetchone()[0],SEG)
    def test_reject_without_second_source(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.execute("DELETE FROM busx_segments")
        self.c.execute("DELETE FROM verified_routes")
        self.c.commit()
        self.add_official('10')
        r=apply_preview(self.c)
        self.assertEqual(r['changes'],[])
        self.assertEqual(r['missing_counts'],{'dual_source_review':1})
        self.assertEqual(self.c.execute('SELECT COUNT(*) FROM busx_segments').fetchone()[0],0)

    def test_linked_child_does_not_create_duplicate_direction(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.execute("DELETE FROM busx_segments")
        self.c.commit()
        self.add_official('10')
        self.c.execute("INSERT INTO official_lines VALUES('10',?)",(json.dumps(dict(id='10',line_id='12',p_route_id='1',line_name='D1001A',line_up='甲-乙',line_down='乙-甲')),))
        for rowid,raw in self.c.execute("SELECT rowid,payload FROM official_relations").fetchall():
            d=json.loads(raw);d['line_id']='1'
            self.c.execute("UPDATE official_relations SET payload=? WHERE rowid=?",(json.dumps(d),rowid))
        self.c.commit()
        r=apply_preview(self.c)
        self.assertEqual(r['missing_counts'],{'recovered_on_copy':1})
        self.assertEqual(r['identity_methods'],{'explicit_parent_relation_owner':1})
        self.assertEqual(self.c.execute("SELECT line_id FROM busx_segments").fetchone()[0],'20261')

    def test_missing_parent_requires_relation_ownership(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.execute("DELETE FROM busx_segments")
        self.c.execute("DELETE FROM busx_lines")
        self.c.commit()
        self.add_official('10')
        self.assertEqual(discover(self.c)[0]['decision'],'invalid_relation')
        for rowid,raw in self.c.execute("SELECT rowid,payload FROM official_relations").fetchall():
            d=json.loads(raw);d['line_id']='1'
            self.c.execute("UPDATE official_relations SET payload=? WHERE rowid=?",(json.dumps(d),rowid))
        self.c.commit()
        r=apply_preview(self.c)
        self.assertEqual(r['added_parent_count'],1)
        self.assertEqual(r['added_stops'],2)

    def test_unlinked_identity_remains_unresolved(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.execute("DELETE FROM busx_segments")
        self.c.commit()
        self.add_official('10')
        self.c.execute("INSERT INTO official_lines VALUES('10',?)",(json.dumps(dict(id='10',line_id='12',line_name='Other',line_up='甲-乙',line_down='乙-甲')),))
        for rowid,raw in self.c.execute("SELECT rowid,payload FROM official_relations").fetchall():
            d=json.loads(raw);d['line_id']='1'
            self.c.execute("UPDATE official_relations SET payload=? WHERE rowid=?",(json.dumps(d),rowid))
        self.c.commit()
        self.assertEqual(discover(self.c)[0]['decision'],'unlinked_identity_conflict')
