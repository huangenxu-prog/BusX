import datetime as dt
import json
import threading
import unittest
import tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import urlopen,Request
from urllib.error import HTTPError
from app_http import handler,targets,combined,Catalogue
from app_reference import ZONE

KEY=("2026seg",2,"2026stop")
H={"segment_id":KEY[0],"position":2,"station_id":KEY[2],"samples":[{"reference_at":"2026-12-07T12:00:00"}],"publication":"disabled","is_realtime":False}
def live(status,arrivals=None):return {**{k:H[k] for k in ("segment_id","position","station_id")},"status":status,"arrivals":arrivals}
class Fake:
    fail=False
    def snapshot(self):return None,"run",{},{"unique_candidate":1},2
    def references(self,keys,now,full_day=False):
        self.full_day=full_day
        if self.fail:raise OSError("missing snapshot")
        return "run",[dict(H,segment_id=s,position=p,station_id=st) for s,p,st in keys]
class AppHttpTests(unittest.TestCase):
    def setUp(self):
        self.cat=Fake();self.live=[live("not_verified")];self.live_error=False
        def fetch(keys):
            if self.live_error:raise OSError("offline")
            return self.live
        self.server=ThreadingHTTPServer(("127.0.0.1",0),handler(self.cat,fetch,lambda:dt.datetime(2026,12,7,9,tzinfo=ZONE)))
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url="http://127.0.0.1:"+str(self.server.server_port)
        self.target="?target=2026seg,2,2026stop"
    def get(self,path,method="GET"):
        try:
            with urlopen(Request(self.url+path,method=method),timeout=5) as r:return r.status,json.load(r)
        except HTTPError as e:
            with e:return e.code,json.load(e)
    def test_reference_batch(self):
        code,r=self.get("/v1/app/references/batch"+self.target)
        self.assertEqual(code,200);self.assertEqual(r["items"],[H])
        self.assertEqual(r["publication"],"disabled")
        self.assertEqual(self.get("/v1/app/status")[1]["matched_stop_occurrences"],2)
    def test_invalid_targets(self):
        for v in ("2026seg,0,2026stop","2026seg,999,2026stop","2026seg,2","bad,2,2026stop"):
            self.assertEqual(self.get("/v1/app/references/batch?target="+v)[0],400)
        with self.assertRaises(ValueError):targets({"target":["2026seg,2,2026stop"]*11})
        self.assertEqual(self.get("/v1/app/status","POST")[0],405)
    def test_combined_priority(self):
        path="/v1/app/arrivals/batch"+self.target
        r=self.get(path)[1]["items"][0]
        self.assertEqual(r["reference_mode"],"historical_candidate")
        self.assertIsNone(r["arrivals"])
        now=dt.datetime(2026,12,7,9,tzinfo=ZONE).timestamp()
        self.live=[dict(live("predicted",[{"bus_id":"b","arrival_epoch":now+60,"travel_seconds":60}]),received_at=now)]
        r=self.get(path)[1]["items"][0]
        self.assertEqual(r["reference_mode"],"realtime")
        self.assertIsNone(r["historical_reference"])
        self.cat.fail=True
        r=self.get(path)[1]["items"][0]
        self.assertEqual(r["reference_mode"],"realtime")
    def test_target_changed_and_mismatch(self):
        changed=combined([KEY],[H],[live("target_changed")])[0]
        self.assertIsNone(changed["historical_reference"])
        self.assertEqual(changed["reference_mode"],"error")
        self.assertEqual(combined([KEY],[H],[live("unexpected")])[0]["status"],"source_error")
        with self.assertRaises(ValueError):combined([KEY],[H],[dict(live("not_verified"),station_id="other")])
    def test_origin_day_no_live_request(self):
        self.live=[]
        code,r=self.get("/v1/app/arrivals/batch?scope=origin_day&target=2026seg,1,2026stop")
        self.assertEqual(code,200)
        self.assertTrue(self.cat.full_day)
        self.assertEqual(r["items"][0]["position"],1)
        self.assertEqual(self.get("/v1/app/arrivals/batch?scope=origin_day&target=2026seg,2,2026stop")[0],400)
        self.assertEqual(self.get("/v1/app/arrivals/batch?scope=unknown&target=2026seg,1,2026stop")[0],400)
    def test_invalid_live_falls_back_on_server(self):
        t=dt.datetime(2026,12,7,9,tzinfo=ZONE).timestamp()
        path="/v1/app/arrivals/batch"+self.target
        self.live=[dict(live("predicted",[{"bus_id":"b","arrival_epoch":t+60,"travel_seconds":60}]),received_at=t-61)]
        r=self.get(path)[1]["items"][0]
        self.assertEqual((r["status"],r["reference_mode"]),("unavailable","historical_candidate"))
        self.live=[dict(live("predicted",[{"bus_id":"b","arrival_epoch":t-1,"travel_seconds":0}]),received_at=t)]
        r=self.get(path)[1]["items"][0]
        self.assertEqual((r["status"],r["reference_mode"]),("no_prediction","historical_candidate"))
        self.assertEqual(r["arrivals"],[])
    def test_history_outage_preserves_live_and_marks_error(self):
        path="/v1/app/arrivals/batch"+self.target
        self.cat.fail=True
        r=self.get(path)[1]["items"][0]
        self.assertEqual((r["status"],r["reference_mode"],r["history_status"]),("source_error","error","error"))
        self.live=[live("refresh_pending")]
        r=self.get(path)[1]["items"][0]
        self.assertEqual((r["status"],r["reference_mode"]),("refresh_pending","pending"))
    def test_live_outage_history_fallback(self):
        self.live_error=True
        path="/v1/app/arrivals/batch"+self.target
        r=self.get(path)[1]["items"][0]
        self.assertEqual((r["reference_mode"],r["live_source_status"]),("historical_candidate","error"))
        self.cat.fail=True
        r=self.get(path)[1]["items"][0]
        self.assertEqual((r["reference_mode"],r["status"]),("error","source_error"))
    def test_empty_sources_are_not_errors(self):
        self.cat.references=lambda keys,now,full_day=False:("run",[dict(H,samples=[])])
        r=self.get("/v1/app/arrivals/batch"+self.target)[1]["items"][0]
        self.assertEqual((r["reference_mode"],r["history_status"],r["live_source_status"]),("unavailable","ok","ok"))
    def test_live_identity_mismatch_not_fallback(self):
        self.live=[dict(live("not_verified"),station_id="2026other")]
        self.assertEqual(self.get("/v1/app/arrivals/batch"+self.target)[0],503)
    def test_catalogue_can_start_without_files(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            cat=Catalogue(root/"missing-business",root/"missing-analysis",root/"missing.db")
            with self.assertRaises((OSError,ValueError,RuntimeError)):cat.snapshot()
    def test_reference_failure(self):
        self.cat.fail=True
        self.assertEqual(self.get("/v1/app/references/batch"+self.target)[0],503)
if __name__=="__main__":unittest.main()
