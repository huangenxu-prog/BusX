import unittest,tempfile,json
from pathlib import Path
from ingest import open_stage,import_snapshot
def raw(rows):return json.dumps(rows,ensure_ascii=False).encode()
class IngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c=open_stage(Path(self.tmp.name)/"stage.db")
    def tearDown(self):
        self.c.close();self.tmp.cleanup()
    def test_preserve_raw_and_idempotency(self):
        data=raw([{"line_id":"001","line_name":"101路","line_up":"甲-乙","line_down":"乙-甲"}])
        first=import_snapshot(self.c,"lines",data)
        self.assertTrue(import_snapshot(self.c,"lines",data)["existing"])
        self.assertEqual(self.c.execute("SELECT count(*) FROM raw_rows").fetchone()[0],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM route_endpoints").fetchone()[0],2)
        self.assertEqual(self.c.execute("SELECT official_id FROM route_endpoints LIMIT 1").fetchone()[0],"001")
    def test_keep_conflicting_station_evidence(self):
        data=raw([{"line_id":"61","station_dual_order":"175","station_name":n} for n in ("甲","乙")])
        import_snapshot(self.c,"relations",data)
        self.assertEqual(self.c.execute("SELECT count(*) FROM station_observations").fetchone()[0],2)
    def test_candidates_not_published(self):
        import_snapshot(self.c,"candidates",raw([{"line_id":"61","origin":"甲","destination":"乙","departures":["2026-12-04 08:00"]}]))
        self.assertEqual(self.c.execute("SELECT count(*) FROM candidate_departures").fetchone()[0],1)
        self.assertIsNone(self.c.execute("SELECT name FROM sqlite_master WHERE name='departure_samples'").fetchone())
    def test_invalid_snapshot_preserves_active(self):
        good=import_snapshot(self.c,"lines",raw([{"line_id":"1","line_name":"1","line_up":"甲-乙"}]))
        with self.assertRaises(ValueError):import_snapshot(self.c,"lines",raw([{"line_id":"2"}]))
        self.assertEqual(self.c.execute("SELECT digest FROM active_snapshots").fetchone()[0],good["digest"])
        self.assertEqual(self.c.execute("SELECT count(*) FROM snapshots").fetchone()[0],1)
if __name__=="__main__":unittest.main()
