import unittest,json,sqlite3,tempfile
from pathlib import Path
from ingest import open_stage,import_snapshot
from analyze import analyze,atomic_json

class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.stage=open_stage(Path(self.tmp.name)/"stage.db")
        self.events=sqlite3.connect(":memory:")
        self.events.execute("CREATE TABLE events(line_id TEXT,vehicle TEXT,direction TEXT,station TEXT,event_type TEXT,event_time TEXT)")
        self.load("lines",[dict(line_id="1",line_name="1路",line_up="甲-丙",line_down="丙-甲")])
        self.load("relations",[self.stop(i,s,n) for i,(s,n) in enumerate([("a","甲"),("b","乙"),("c","丙")],1)])
        self.events.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)",[
            ("1","v","1",s,k,"2026-12-04 08:"+m+":00")
            for s,k,m in [("a","2","00"),("b","1","10"),("c","1","20")]])
    def tearDown(self):
        self.stage.close();self.events.close();self.tmp.cleanup()
    def stop(self,i,s,n,seg="A"):
        return dict(line_id="1",segmentid=seg,station_number=str(i),station_dual_order=s,station_name=n)
    def load(self,k,rows):
        import_snapshot(self.stage,k,json.dumps(rows,ensure_ascii=False).encode())
    def run_analysis(self):
        return analyze(self.stage,self.events,"2026-12-04","2026-12-05")
    def test_complete_and_missing_reverse(self):
        r=self.run_analysis()
        self.assertEqual(r["counts"]["candidate_journeys"],1)
        self.assertEqual(r["counts"]["missing_path"],1)
        self.assertEqual(r["observed_event_bounds"][2],3)
    def test_shared_prefix_is_ambiguous(self):
        self.load("lines",[dict(line_id="1",line_name="1路",line_up="甲-丙"),dict(line_id="1",line_name="1路",line_up="甲-乙")])
        self.load("relations",[self.stop(1,"a","甲"),self.stop(2,"b","乙"),self.stop(3,"c","丙"),
                               self.stop(1,"a","甲","B"),self.stop(2,"b","乙","B")])
        r=self.run_analysis()
        self.assertEqual(r["counts"]["candidate_journeys"],0)
        self.assertEqual(r["counts"]["ambiguous_journey"],2)
    def test_window(self):
        self.assertEqual(analyze(self.stage,self.events,"2026-12-05","2026-12-06")["counts"]["no_events"],2)
    def test_atomic_report(self):
        p=Path(self.tmp.name)/"report.json"
        atomic_json(p,self.run_analysis())
        self.assertEqual(json.loads(p.read_text())["status"],"candidate_only")
if __name__=="__main__":unittest.main()
