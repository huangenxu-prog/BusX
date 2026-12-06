import unittest,json,tempfile,sqlite3
from pathlib import Path
from prepare import prepare,digest
from backup import backup
from catalog import connect
from publish import apply

def fixture():
    m={"directions":[{"source_id":"001","name":"1路","origin":"甲","destination":"乙",
        "status":"unique_candidate","official_snapshot":"s1","candidates":[{"official_id":"01","origin":"甲","destination":"乙"}]}]}
    a={"status":"candidate_only","line_snapshot":"s1","directions":[{"official_id":"01","origin":"甲","destination":"乙",
        "status":"candidate","journeys":[{"status":"candidate","date":"2026-12-04","departure":"08:00"},
        {"status":"candidate","date":"2026-12-04","departure":"09:00"}]}]}
    mr,ar=[json.dumps(x,ensure_ascii=False).encode() for x in (m,a)]
    r={"mapping_sha256":digest(mr),"analysis_sha256":digest(ar),"revision":"r1","reviewer":"fixture",
        "directions":[{"source_id":"001","reason":"synthetic evidence","journey_indexes":[1]}]}
    return mr,ar,r
class Tests(unittest.TestCase):
    def test_selected_only(self):
        doc=prepare(*fixture())
        self.assertEqual(doc["directions"][0]["samples"][0]["departures"],["09:00"])
    def test_changed_evidence(self):
        m,a,r=fixture()
        with self.assertRaises(ValueError):prepare(m+b" ",a,r)
    def test_bad_index(self):
        m,a,r=fixture();r["directions"][0]["journey_indexes"]=[-1]
        with self.assertRaises(ValueError):prepare(m,a,r)
    def test_ambiguous_mapping(self):
        m,a,r=fixture();obj=json.loads(m);obj["directions"][0]["status"]="ambiguous"
        m=json.dumps(obj).encode();r["mapping_sha256"]=digest(m)
        with self.assertRaises(ValueError):prepare(m,a,r)
    def test_publish_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src.db";dst=Path(tmp)/"backup.db"
            c=connect(src)
            try:
                apply(c,prepare(*fixture()))
                backup(src,dst)
                with sqlite3.connect(dst) as d:
                    self.assertEqual(d.execute("SELECT departure FROM departure_samples").fetchall(),[("09:00",)])
                with self.assertRaises(ValueError):backup(src,dst)
            finally:c.close()
if __name__=="__main__":unittest.main()
