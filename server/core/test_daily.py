import unittest,tempfile,json,sqlite3,datetime as dt
from pathlib import Path
from daily import run
class DailyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.source=root/"raw";self.source.mkdir()
        self.root=root/"analysis"
        (self.source/"lines_clean.json").write_text(json.dumps([dict(line_id="1",line_name="1路",line_up="甲-乙")]))
        (self.source/"relations_clean.json").write_text(json.dumps([
            dict(line_id="1",segmentid="s",station_number=str(i),station_dual_order=s,station_name=n)
            for i,s,n in [(1,"a","甲"),(2,"b","乙")]]))
        with sqlite3.connect(self.source/"city_events.db") as c:
            c.execute("CREATE TABLE events(line_id TEXT,vehicle TEXT,direction TEXT,station TEXT,event_type TEXT,event_time TEXT)")
            c.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)",[
                ("1","v","1","a","2","2026-12-04 08:00:00"),("1","v","1","b","1","2026-12-04 08:20:00")])
    def tearDown(self):self.tmp.cleanup()
    def test_success(self):
        result=run(self.source,self.root,dt.date(2026,12,5))
        self.assertEqual(result["counts"]["candidate_journeys"],1)
        self.assertEqual(json.loads((self.root/"latest.json").read_text()),result)
    def test_failure_retains_previous(self):
        run(self.source,self.root,dt.date(2026,12,5))
        old=(self.root/"latest.json").read_bytes()
        with self.assertRaises(ValueError):run(self.source,self.root,dt.date(2027,1,1))
        self.assertEqual(old,(self.root/"latest.json").read_bytes())
    def test_isolation(self):
        with self.assertRaises(ValueError):run(self.source,self.source/"analysis",dt.date(2026,12,5))
    def test_repeat_preserves_runs(self):
        a=run(self.source,self.root,dt.date(2026,12,5))
        b=run(self.source,self.root,dt.date(2026,12,5))
        self.assertNotEqual(a["run_id"],b["run_id"])
        self.assertTrue((self.root/a["run_id"]/"analysis.json").is_file())
if __name__=="__main__":unittest.main()
