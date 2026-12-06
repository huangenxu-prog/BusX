import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from artifact_retention import cleanup,managed

class ArtifactTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.a=Path(tmp.name)/"analysis";self.a.mkdir()
        self.b=Path(tmp.name)/"business";self.b.mkdir()
        self.today=dt.date(2026,12,13)
        self.old=self.make("2026-12-06","a",1)
        self.previous=self.make("2026-12-07","b",2)
        self.current=self.make("2026-12-14","c",3)
        self.write(self.b/"latest.json",self.current)
        self.write(self.a/"latest.json",{"run_id":self.current["run_id"]})
        self.write(self.a/"maintenance_latest.json",{"analysis":{"run_id":self.current["run_id"]},"business":self.current})
    def write(self,p,x):p.write_text(json.dumps(x))
    def make(self,date,letter,t):
        run=date+"-"+letter*32
        name=run+"-"+letter*32+".db"
        p=self.a/run;p.mkdir()
        self.write(p/"summary.json",{"run_id":run})
        (p/"stage.db").touch();(p/"analysis.json").touch()
        (self.b/name).touch();os.utime(self.b/name,(t,t))
        return {"run_id":run,"database":name}
    def test_preview_apply_and_protection(self):
        preview=cleanup(self.a,self.b,self.today)
        self.assertEqual(preview["business_files"],[self.old["database"]])
        self.assertTrue((self.b/self.old["database"]).exists())
        result=cleanup(self.a,self.b,self.today,True)
        self.assertEqual(result["analysis_runs"],[self.old["run_id"]])
        self.assertFalse((self.b/self.old["database"]).exists())
        self.assertFalse((self.a/self.old["run_id"]).exists())
        self.assertTrue((self.b/self.previous["database"]).exists())
        self.assertTrue((self.a/self.previous["run_id"]).exists())
        self.assertTrue((self.b/self.current["database"]).exists())
    def test_unknown_analysis_files_protected(self):
        p=self.a/self.old["run_id"]/"unknown"
        p.touch()
        cleanup(self.a,self.b,self.today,True)
        self.assertTrue(p.exists())
    def test_invalid_pointer_prevents_delete(self):
        self.write(self.b/"latest.json",dict(self.current,database="../outside.db"))
        with self.assertRaises(ValueError):cleanup(self.a,self.b,self.today,True)
        self.assertTrue((self.b/self.old["database"]).exists())
    def test_wrong_roots_refused(self):
        with self.assertRaises(ValueError):managed(self.a,self.b,self.today,True)
if __name__=="__main__":unittest.main()
