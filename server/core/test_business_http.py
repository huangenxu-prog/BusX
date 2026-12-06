import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import urlopen,Request
from urllib.error import HTTPError
from business_snapshot import SCHEMA
from business_http import handler

class HttpTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.did="a"*64
        self.name="2026-12-07-"+"b"*32+"-"+"c"*32+".db"
        self.meta={"status":"candidate_only","publication":"disabled","coverage":"unverified",
            "start":"2026-11-30","end_exclusive":"2026-12-07","line_snapshot":"L","relation_snapshot":"R","counts":{}}
        with sqlite3.connect(self.root/self.name) as c:
            c.executescript(SCHEMA)
            c.executemany("INSERT INTO metadata VALUES(?,?)",[(k,json.dumps(v)) for k,v in self.meta.items()])
            c.execute("INSERT INTO directions VALUES(?,?,?,?,?,?,?)",(self.did,"1","1路","A","B","1","strict"))
            c.execute("INSERT INTO route_labels VALUES(?,?)",(self.did,"1路"))
            c.execute("INSERT INTO stops VALUES(?,?,?,?,?)",(self.did,1,"s","p","A"))
        self.pointer=dict(self.meta,run_id="test",database=self.name)
        self.write_pointer()
        self.server=ThreadingHTTPServer(("127.0.0.1",0),handler(self.root))
        thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url="http://127.0.0.1:"+str(self.server.server_port)
    def write_pointer(self):
        (self.root/"latest.json").write_text(json.dumps(self.pointer))
    def get(self,path,method="GET"):
        try:
            with urlopen(Request(self.url+path,method=method),timeout=5) as r:
                return r.status,json.load(r)
        except HTTPError as e:
            with e:return e.code,json.load(e)
    def test_read_only_endpoints(self):
        self.assertEqual(self.get("/v1/status")[0],200)
        status,body=self.get("/v1/routes/search?label=1%E8%B7%AF")
        self.assertEqual(status,200)
        self.assertEqual(body["routes"][0]["id"],self.did)
        self.assertEqual(body["publication"],"disabled")
        self.assertEqual(self.get("/v1/directions/"+self.did)[0],200)
        self.assertEqual(self.get("/v1/directions/"+"f"*64)[0],404)
        self.assertEqual(self.get("/v1/directions/"+self.did+"/stops/1/observations?date=2026-12-05")[1]["status"],"no_observations")
        self.assertEqual(self.get("/v1/status","POST")[0],405)
    def test_yesterday_reference(self):
        with sqlite3.connect(self.root/self.name) as c:
            c.execute("INSERT INTO stops VALUES(?,?,?,?,?)",(self.did,2,"s2","p2","B"))
            for jid,day,t in (("old","2026-12-04","09:00:00"),("yesterday","2026-12-05","10:15:00"),("today","2026-12-06","11:00:00")):
                c.execute("INSERT INTO journeys VALUES(?,?,?,?)",(jid,self.did,day,day+"T"+t))
                c.execute("INSERT INTO observations VALUES(?,?,?,?)",(jid,1,day+"T"+t,"2"))
                c.execute("INSERT INTO observations VALUES(?,?,?,?)",(jid,2,day+"T10:30:00","1"))
        prefix="/v1/directions/"+self.did+"/stops/"
        status,body=self.get(prefix+"1/yesterday-reference?date=2026-12-06")
        self.assertEqual(status,200)
        self.assertEqual(body["status"],"candidate_only")
        self.assertFalse(body["is_realtime"])
        self.assertEqual(body["source_date"],"2026-12-05")
        self.assertEqual(body["samples"],[{"observed_at":"2026-12-05T10:15:00","reference_at":"2026-12-06T10:15:00","event_type":"2"}])
        self.assertEqual(self.get(prefix+"2/yesterday-reference?date=2026-12-06")[1]["samples"][0]["event_type"],"1")
        self.assertEqual(self.get(prefix+"1/yesterday-reference?date=2026-12-04")[1]["reason"],"no_yesterday_observations")
        self.assertEqual(self.get(prefix+"1/yesterday-reference?date=2026-12-08")[1]["reason"],"yesterday_outside_snapshot")
        self.assertEqual(self.get(prefix+"3/yesterday-reference?date=2026-12-06")[0],404)
        self.assertEqual(self.get(prefix+"0/yesterday-reference?date=2026-12-06")[0],400)
        self.assertEqual(self.get(prefix+"1/yesterday-reference?date=bad")[0],400)
    def test_invalid_queries(self):
        self.assertEqual(self.get("/v1/routes/search?label=x&label=y")[0],400)
        self.assertEqual(self.get("/v1/directions/"+self.did+"/stops/1/observations?date=bad")[0],400)
    def test_bad_pointer(self):
        self.pointer["database"]="../outside.db"
        self.write_pointer()
        self.assertEqual(self.get("/v1/status")[0],503)
    def test_pointer_metadata_mismatch(self):
        self.pointer["line_snapshot"]="wrong"
        self.write_pointer()
        self.assertEqual(self.get("/v1/status")[0],503)
if __name__=="__main__":unittest.main()
