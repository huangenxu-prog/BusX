import unittest,tempfile,json
from pathlib import Path
from ingest import open_stage,import_snapshot
from reconcile import review
def detail(sid,name="D1001",o="甲",d="乙"):
    return {"line":{"lineId":sid,"name":name,"startSn":o,"endSn":d}}
class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c=open_stage(Path(self.tmp.name)/"stage.db")
        self.load([{"line_id":"001","line_name":"地铁专线D1001","line_up":"甲-乙","line_down":"乙-甲"}])
    def tearDown(self):
        self.c.close();self.tmp.cleanup()
    def load(self,rows):
        import_snapshot(self.c,"lines",json.dumps(rows,ensure_ascii=False).encode())
    def test_direction(self):
        rows=review(self.c,[detail("A"),detail("B",o="乙",d="甲")])["directions"]
        self.assertEqual([r["status"] for r in rows],["unique_candidate","unique_candidate"])
        self.assertEqual(rows[1]["candidates"][0]["origin"],"乙")
    def test_branch_not_collapsed(self):
        self.assertEqual(review(self.c,[detail("A","D1001A")])["counts"],{"unmatched":1})
    def test_official_conflict(self):
        self.load([{"line_id":i,"line_name":"D1001","line_up":"甲-乙"} for i in ("001","002")])
        self.assertEqual(review(self.c,[detail("A")])["counts"],{"ambiguous":1})
    def test_source_conflict(self):
        self.assertEqual(review(self.c,[detail("A"),detail("B")])["counts"],{"source_conflict":2})
    def test_wrong_endpoint(self):
        self.assertEqual(review(self.c,[detail("A",d="丙")])["counts"],{"unmatched":1})
    def test_duplicate_source(self):
        with self.assertRaises(ValueError):review(self.c,[detail("A"),detail("A")])
if __name__=="__main__":unittest.main()
