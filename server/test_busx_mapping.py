import json
import unittest
from test_busx_arrivals import fixture, SOURCE, SEG, A, B
from busx_mapping_review import plan
from busx_mapping_apply import apply_selection
from busx_special_review import project, review
from busx_arrivals import resolve_target
from test_busx_govern import catalog

class MappingTests(unittest.TestCase):
    def setUp(self):
        self.c=fixture()
        self.addCleanup(self.c.close)
        self.selection={"directions":[[SEG,SOURCE]],"stops":[[SEG,SOURCE,1]]}

    def test_plan_read_only(self):
        result=plan(self.c)
        self.assertEqual(result["direction_counts"],{"review_candidate":1})
        self.assertEqual(result["unique_new_stop_pairs"],1)
        self.assertEqual(result["stop_occurrence_counts"],{"review_candidate":1,"coordinate_review":1})
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_source_mapping").fetchone()[0],0)

    def test_preview_and_apply(self):
        result=plan(self.c)
        self.assertEqual(apply_selection(self.c,result,self.selection)["new_physical_pairs"],1)
        self.assertIsNone(resolve_target(self.c,SEG,1))
        self.assertTrue(apply_selection(self.c,result,self.selection,True)["applied"])
        self.assertIsNotNone(resolve_target(self.c,SEG,1))
        self.assertIsNone(resolve_target(self.c,SEG,2))

    def test_stale_evidence(self):
        result=plan(self.c)
        self.c.execute("UPDATE busx_stations SET latitude=29.90001 WHERE id=?",(A,))
        self.c.commit()
        with self.assertRaises(ValueError):
            apply_selection(self.c,result,self.selection,True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_source_mapping").fetchone()[0],0)

    def test_coordinate_rejection(self):
        result=plan(self.c)
        self.selection["stops"].append([SEG,SOURCE,2])
        with self.assertRaises(ValueError):
            apply_selection(self.c,result,self.selection,True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_source_mapping").fetchone()[0],0)

    def test_write_failure_rolls_back(self):
        result=plan(self.c)
        self.c.execute("""CREATE TRIGGER fail_station BEFORE INSERT ON busx_source_mapping
            WHEN NEW.entity_type='station_physical' BEGIN SELECT RAISE(ABORT,'test'); END""")
        self.c.commit()
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            apply_selection(self.c,result,self.selection,True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_source_mapping").fetchone()[0],0)
        self.assertEqual(self.c.execute("SELECT status FROM verified_routes").fetchone()[0],"pending_validation")

    def test_existing_stop_conflict(self):
        self.c.execute("INSERT INTO busx_source_mapping VALUES('station_physical','other','chelaile','physical-a','verified',NULL)")
        self.c.commit()
        result=plan(self.c)
        self.assertEqual(result["stop_occurrence_counts"]["verified_stop_conflict"],1)
        self.assertEqual(result["unique_new_stop_pairs"],0)

    def test_same_query_id_different_physical_stops(self):
        raw=self.c.execute("SELECT payload FROM verified_routes").fetchone()[0]
        d=json.loads(raw)
        d["stations"][1]["sId"]="a"
        d["stations"][1]["wgsLat"]=29.91
        self.c.execute("UPDATE verified_routes SET payload=?",(json.dumps(d),))
        self.c.commit()
        result=plan(self.c)
        self.assertEqual(result["unique_new_stop_pairs"],2)
        self.selection["stops"].append([SEG,SOURCE,2])
        apply_selection(self.c,result,self.selection,True)
        self.assertEqual(resolve_target(self.c,SEG,1)["station_id"],"a")
        self.assertEqual(resolve_target(self.c,SEG,2)["station_id"],"a")
        self.assertEqual(resolve_target(self.c,SEG,2)["target_order"],2)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_source_mapping WHERE entity_type='station_physical'").fetchone()[0],2)

    def test_missing_physical_identity(self):
        d=json.loads(self.c.execute("SELECT payload FROM verified_routes").fetchone()[0])
        del d["stations"][0]["physicalStId"]
        self.c.execute("UPDATE verified_routes SET payload=?",(json.dumps(d),))
        self.c.commit()
        result=plan(self.c)
        self.assertEqual(result["stop_occurrence_counts"]["missing_physical_identity"],1)
        with self.assertRaises(ValueError):
            apply_selection(self.c,result,self.selection,True)

    def test_physical_identity_change_blocks_target(self):
        result=plan(self.c)
        apply_selection(self.c,result,self.selection,True)
        d=json.loads(self.c.execute("SELECT payload FROM verified_routes").fetchone()[0])
        d["stations"][0]["physicalStId"]="different-platform"
        self.c.execute("UPDATE verified_routes SET payload=?",(json.dumps(d),))
        self.c.commit()
        self.assertIsNone(resolve_target(self.c,SEG,1))

    def test_legacy_approval_remains_readable(self):
        from busx_approve import approve
        approve(self.c,SOURCE,SEG,True)
        d=json.loads(self.c.execute("SELECT payload FROM busx_source_mapping WHERE entity_type='segment'").fetchone()[0])
        for p in d["positions"]: p.pop("physical_station_id")
        self.c.execute("UPDATE busx_source_mapping SET payload=? WHERE entity_type='segment'",(json.dumps(d),))
        self.c.execute("INSERT INTO busx_source_mapping VALUES('station',?,'chelaile','a','verified',NULL)",(A,))
        self.c.commit()
        self.assertIsNotNone(resolve_target(self.c,SEG,1))
        result=plan(self.c)
        self.assertEqual(result["direction_counts"],{"existing_mapping":1})
        apply_selection(self.c,result,{"stops":[[SEG,SOURCE,1]]},True)
        self.assertIsNotNone(resolve_target(self.c,SEG,1))

    def test_static_sequence_change(self):
        self.c.execute("DELETE FROM busx_route_stops WHERE position=2")
        self.c.commit()
        self.assertEqual(plan(self.c)["blocked_counts"],{"static_sequence_differs":1})

class SpecialTests(unittest.TestCase):
    def test_projection_and_original_protection(self):
        c=catalog()
        self.addCleanup(c.close)
        raw=c.execute("SELECT payload FROM verified_routes").fetchone()[0]
        d=json.loads(raw)
        d["stations"].append(dict(order=999,sId="999$1$1",sn="特殊记录"))
        raw=json.dumps(d)
        c.execute("UPDATE verified_routes SET payload=?",(raw,))
        c.execute("DELETE FROM busx_route_stops")
        c.commit()
        projected,extra=project(SOURCE,raw)
        self.assertEqual(len(projected["stations"]),2)
        self.assertEqual(extra[0]["index"],2)
        result=review(c)
        self.assertFalse(result["publication_allowed"])
        self.assertEqual(result["conditional_new_segments"],1)
        self.assertEqual(c.execute("SELECT payload FROM verified_routes").fetchone()[0],raw)
        self.assertEqual(c.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0],0)

if __name__=="__main__":
    unittest.main()
