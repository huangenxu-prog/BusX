import unittest,tempfile,threading,json
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from catalog import connect,read_reference
from publish import apply
from reference_api import handler

def fixture():
    return {"schema":1,"revision":"fixture-1","directions":[
      {"source_id":"0575169646716","name":"地铁专线D1001","origin":"平水公交站","destination":"鉴湖",
       "evidence":{"status":"approved","reference":"synthetic fixture"},
       "samples":[{"date":"2026-12-04","departures":["08:50","09:11"]}]}]}

class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        self.c=connect(self.path)
    def tearDown(self):
        self.c.close();self.tmp.cleanup()
    def test_repeat_preserves_identity(self):
        d=fixture();apply(self.c,d)
        before=self.c.execute("SELECT direction_id FROM direction_sources").fetchone()
        d["directions"][0]["name"]="D1001"
        apply(self.c,d)
        self.assertEqual(before,self.c.execute("SELECT direction_id FROM direction_sources").fetchone())
    def test_reject_candidates(self):
        d=fixture();d["directions"][0]["evidence"]["status"]="candidate"
        with self.assertRaises(ValueError):apply(self.c,d)
        self.assertEqual(self.c.execute("SELECT count(*) FROM directions").fetchone()[0],0)
    def test_atomic_rollback(self):
        d=fixture();apply(self.c,d)
        d["directions"][0]["samples"][0]["departures"]=["10:00"]
        bad=dict(d["directions"][0],source_id="other",samples=[{"date":"2026-12-04","departures":["99:99"]}])
        d["directions"].append(bad)
        with self.assertRaises(ValueError):apply(self.c,d)
        self.assertEqual(read_reference(self.c,"chelaile","0575169646716","2026-12-06")["departures"],["08:50","09:11"])
    def test_http(self):
        apply(self.c,fixture())
        server=ThreadingHTTPServer(("127.0.0.1",0),handler(self.path))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            root="http://127.0.0.1:"+str(server.server_port)
            with urlopen(root+"/v1/departure-references/0575169646716?date=2026-12-06") as r:
                self.assertEqual(json.load(r)["departures"],["08:50","09:11"])
            with self.assertRaises(HTTPError) as err:urlopen(root+"/v1/departure-references/unknown?date=2026-12-06")
            self.assertEqual(err.exception.code,404)
        finally:
            server.shutdown();server.server_close();thread.join()

if __name__=="__main__":unittest.main()
