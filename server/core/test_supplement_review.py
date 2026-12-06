import unittest
import test_app_mapping
from supplement_review import diagnose

class SupplementTests(unittest.TestCase):
    def setUp(self):
        f=test_app_mapping.MappingTests("test_unique_identity")
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.c=f.c;self.l=f.l

    def test_empty_sequence_with_unique_identities(self):
        self.l.execute("DELETE FROM busx_route_stops WHERE segment_id='s'")
        r=diagnose(self.c,self.l)
        self.assertEqual(r["counts"],{"empty_sequence_candidate":1})
        self.assertEqual(r["proposed_stop_occurrences"],2)
        self.assertEqual([x["station_id"] for x in r["directions"][0]["proposed_stops"]],["a","b"])
        self.assertEqual(self.l.execute("SELECT count(*) FROM busx_route_stops WHERE segment_id='s'").fetchone()[0],0)

    def test_missing_station_identity(self):
        self.l.execute("DELETE FROM busx_route_stops WHERE segment_id='s'")
        self.l.execute("DELETE FROM busx_stations WHERE id='b'")
        r=diagnose(self.c,self.l)
        self.assertEqual(r["counts"],{"station_identity_review":1})
        self.assertEqual(r["directions"][0]["missing_physical_ids"],["pb"])
        self.assertEqual(r["proposed_stop_occurrences"],0)

    def test_duplicate_physical_identity(self):
        self.l.execute("DELETE FROM busx_route_stops WHERE segment_id='s'")
        self.l.execute("INSERT INTO busx_stations VALUES('a2','pa')")
        self.assertEqual(diagnose(self.c,self.l)["counts"],{"station_identity_review":1})

    def test_different_existing_sequence_not_overwritten(self):
        self.l.execute("UPDATE busx_route_stops SET station_id='c' WHERE segment_id='s' AND position=2")
        r=diagnose(self.c,self.l)
        self.assertEqual(r["counts"],{"existing_sequence_review":1})
        self.assertEqual(r["directions"][0]["candidate_only_ids"],["pb"])
        self.assertEqual(r["directions"][0]["legacy_only_ids"],["pc"])
        self.assertEqual(r["proposed_stop_occurrences"],0)

    def test_competing_empty_sequences(self):
        self.l.execute("DELETE FROM busx_route_stops WHERE segment_id='s'")
        self.c.execute("INSERT INTO directions VALUES('d2','10','10路','A','B','2','strict')")
        self.c.execute("INSERT INTO stops SELECT 'd2',position,event_station_id,physical_source_id,label FROM stops WHERE direction_id='d'")
        r=diagnose(self.c,self.l)
        self.assertEqual(r["counts"],{"competing_segment_review":2})
        self.assertEqual(r["proposed_stop_occurrences"],0)

    def test_no_matching_endpoint(self):
        self.l.execute("UPDATE busx_segments SET end_name='C' WHERE id='s'")
        self.assertEqual(diagnose(self.c,self.l)["counts"],{"endpoint_mismatch_review":1})

    def test_existing_unique_mapping_not_changed(self):
        r=diagnose(self.c,self.l)
        self.assertEqual(r["baseline_counts"],{"unique_candidate":1})
        self.assertEqual(r["directions"],[])

if __name__=="__main__":unittest.main()
