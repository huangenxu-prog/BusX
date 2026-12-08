"""Loopback App pilot: exact target batch references, optional existing live API.
Candidate historical times remain separate from live arrivals. Never publishes.
"""
import argparse
import datetime as dt
import http.client
import json
import math
import os
import re
import sqlite3
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs,urlencode
from app_reference import ZONE,target_index,target_reference,select
from business_http import latest
from business_query import metadata
from segment_bridge import bridge
from planned_origin import PlannedOrigins
from remote_estimates import MAX_BYTES as ESTIMATE_MAX_BYTES

TARGET=re.compile(r"(2026[A-Za-z0-9_-]+),([1-9][0-9]{0,2}),(2026[A-Za-z0-9_-]+)")
RUN=re.compile(r"\d{4}-\d{2}-\d{2}-[a-f0-9]{32}")

def targets(q):
    if set(q)!={"target"} or not 1<=len(q["target"])<=10:raise ValueError("target count")
    out=[]
    for value in q["target"]:
        m=TARGET.fullmatch(value)
        if not m or int(m[2])>=999:raise ValueError("target identity")
        out.append((m[1],int(m[2]),m[3]))
    return out

def read_only(path):
    return sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=5)

class Catalogue:
    def __init__(self,business,analysis,legacy,multi_day=False,origin_index=None):
        self.multi_day=multi_day
        self.business=Path(business);self.analysis=Path(analysis).resolve()
        self.legacy=Path(legacy).resolve()
        self.lock=threading.Lock();self.cached=None
        self.plans=PlannedOrigins.load(origin_index) if origin_index is not None else None
    def snapshot(self):
        with self.lock:
            path,pointer=latest(self.business)
            run=pointer["run_id"]
            if not RUN.fullmatch(run):raise ValueError("invalid run")
            stage=(self.analysis/run/"stage.db").resolve(strict=True)
            if stage.parent!=self.analysis/run:raise ValueError("stage outside run")
            # A new immutable snapshot or catalogue file invalidates the cache.
            stat=self.legacy.stat()
            key=(path,run,stat.st_ino,stat.st_size,stat.st_mtime_ns)
            if self.cached and self.cached[0]==key:return self.cached[1:]
            with closing(read_only(path)) as c, closing(read_only(self.legacy)) as l, closing(read_only(stage)) as s:
                for db in (c,l,s):db.execute("BEGIN")
                meta=metadata(c)
                if any(meta.get(k)!=pointer.get(k) for k in ("start","end_exclusive","line_snapshot","relation_snapshot","counts")):
                    raise ValueError("snapshot metadata mismatch")
                m=bridge(c,l,s)
                result=(path,run,target_index(m),m["counts"],m["matched_stop_occurrences"])
            self.cached=(key,*result)
            return result
    def references(self,keys,now,full_day=False):
        path,run,index,counts,stops=self.snapshot()
        planned={}
        if full_day and self.plans is not None:
            try:
                with closing(read_only(self.legacy)) as legacy:
                    legacy.execute("BEGIN")
                    planned=self.plans.references(legacy,keys,now)
            except (OSError,ValueError,sqlite3.Error):
                # An unavailable optional index must not remove observed references.
                planned={}
        with closing(read_only(path)) as c:
            c.execute("BEGIN")
            return run,[planned[k] if k in planned else
                        target_reference(c,index,*k,now,full_day=full_day,multi_day=self.multi_day)
                        for k in keys]

def fetch_live(port,keys):
    # Fixed loopback endpoint; no redirect or direct provider request.
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=18)
    try:
        q=urlencode([("target",f"{sid},{p},{st}") for sid,p,st in keys])
        conn.request("GET","/v1/arrivals/batch?"+q)
        response=conn.getresponse()
        raw=response.read(2_000_001)
        if response.status==429 or response.status>=500:raise OSError("live source unavailable")
        if response.status!=200 or len(raw)>2_000_000:raise ValueError("live response")
        rows=json.loads(raw)["items"]
        if not isinstance(rows,list) or len(rows)!=len(keys):raise ValueError("live cardinality")
        for r,k in zip(rows,keys):
            if (r.get("segment_id"),r.get("position"),r.get("station_id"))!=k:raise ValueError("live target mismatch")
        return rows
    finally:conn.close()

def normalize_live(row,now):
    """Validate upstream predictions before selecting the display state."""
    if row.get("status")!="predicted":return row
    def number(x):return type(x) in (float,int) and math.isfinite(x)
    t=now.timestamp();received=row.get("received_at")
    if not number(received) or not -5<=t-received<=60:
        return dict(row,status="unavailable",arrivals=[])
    predictions=row.get("arrivals")
    if not isinstance(predictions,list):predictions=[]
    valid=[x for x in predictions if isinstance(x,dict)
           and isinstance(x.get("bus_id"),str) and x["bus_id"].strip()
           and number(x.get("arrival_epoch")) and t<=x["arrival_epoch"]<=t+86400
           and number(x.get("travel_seconds")) and 0<=x["travel_seconds"]<=86400]
    valid.sort(key=lambda x:x["arrival_epoch"])
    return dict(row,status="predicted" if valid else "no_prediction",arrivals=valid)

def combined(keys,historical,live):
    if len(keys)!=len(historical) or len(keys)!=len(live):raise ValueError("batch cardinality")
    out=[]
    for k,h,r in zip(keys,historical,live):
        if any((x.get("segment_id"),x.get("position"),x.get("station_id"))!=k for x in (h,r)):
            raise ValueError("batch identity mismatch")
        item=select(r,h)
        status=r.get("status")
        if status not in ("predicted","no_prediction","empty","not_verified","unavailable","refresh_pending"):
            out.append(dict(r,status="target_changed" if status=="target_changed" else "source_error",
                            reference_mode="error",historical_reference=None))
        else:
            out.append(dict(r,reference_mode=item["mode"],historical_reference=item["historical_reference"]))
    return out

def handler(catalogue,live=None,clock=lambda:dt.datetime.now(ZONE),estimate_file=None):
    estimate_lock=threading.Lock()
    estimate_cache=None
    def estimate_snapshot():
        nonlocal estimate_cache
        with estimate_lock:
            path=Path(estimate_file)
            with path.open("rb") as f:
                stat=os.fstat(f.fileno())
                key=(stat.st_ino,stat.st_size,stat.st_mtime_ns)
                if estimate_cache and estimate_cache[0]==key:return estimate_cache[1:]
                raw=f.read(ESTIMATE_MAX_BYTES+1)
            if len(raw)>ESTIMATE_MAX_BYTES:raise ValueError("estimate file size")
            snap=json.loads(raw)
            if snap.get("schema")!=1 or snap.get("is_realtime") is not False or snap.get("source")!="matched_historical_observations":raise ValueError("estimate schema")
            coverage={k:snap[k] for k in ("schema","service_date","bounds")}
            estimate_cache=(key,raw,coverage)
            return raw,coverage
    class Handler(BaseHTTPRequestHandler):
        def reply(self,code,body):
            raw=json.dumps(body,ensure_ascii=False).encode()
            self.reply_raw(code,raw)
        def reply_raw(self,code,raw):
            self.send_response(code)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers();self.wfile.write(raw)
        def do_GET(self):
            try:
                u=urlsplit(self.path)
                q=parse_qs(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=11)
                if u.path in ("/v1/app/estimate-coverage","/v1/app/estimates/daily") and not q:
                    if estimate_file is None:
                        self.reply(404,{"status":"estimate_not_configured"});return
                    raw,coverage=estimate_snapshot()
                    if u.path.endswith("estimate-coverage"):
                        self.reply(200,coverage);return
                    if coverage["service_date"]!=clock().astimezone(ZONE).date().isoformat():
                        self.reply(404,{"status":"estimate_day_unavailable"});return
                    self.reply_raw(200,raw);return
                if u.path=="/v1/app/status" and not q:
                    _,run,_,counts,stops=catalogue.snapshot()
                    self.reply(200,{"status":"candidate_only","run_id":run,"counts":counts,"matched_stop_occurrences":stops,"publication":"disabled"})
                    return
                if u.path not in ("/v1/app/references/batch","/v1/app/arrivals/batch"):
                    self.reply(404,{"status":"unknown_endpoint"});return
                scope=q.pop("scope",None)
                if scope is not None and (u.path!="/v1/app/arrivals/batch" or scope!=["origin_day"]):
                    self.reply(400,{"status":"invalid_scope"});return
                try:keys=targets(q)
                except ValueError:self.reply(400,{"status":"invalid_target"});return
                if scope is not None:
                    if any(k[1]!=1 for k in keys):
                        self.reply(400,{"status":"origin_only"});return
                    run,items=catalogue.references(keys,clock(),full_day=True)
                    self.reply(200,{"run_id":run,"publication":"disabled","items":items});return
                if u.path.endswith("/arrivals/batch"):
                    # A transport outage can use independently matched history;
                    # a malformed response or identity mismatch must not.
                    live_failed=False
                    try:
                        if live is None:raise OSError("live adapter unavailable")
                        upstream=live(keys)
                        if not isinstance(upstream,list) or len(upstream)!=len(keys) or any(
                            not isinstance(r,dict) or (r.get("segment_id"),r.get("position"),r.get("station_id"))!=k
                            for r,k in zip(upstream,keys)):raise ValueError("live target mismatch")
                    except (OSError,http.client.HTTPException):
                        live_failed=True
                        upstream=[dict(segment_id=s,position=p,station_id=st,
                                       status="unavailable",arrivals=[]) for s,p,st in keys]
                    now=clock()
                    rows=[normalize_live(r,now) for r in upstream]
                    try:
                        run,historical=catalogue.references(keys,now)
                        items=combined(keys,historical,rows)
                        for item in items:
                            item["history_status"]="ok"
                            item["live_source_status"]="error" if live_failed else "ok"
                            if live_failed and item["reference_mode"]!="historical_candidate":
                                item.update(status="source_error",reference_mode="error")
                    except (OSError,ValueError,KeyError,sqlite3.Error,RuntimeError):
                        run=None
                        items=[]
                        for r in rows:
                            mode=("realtime" if r.get("status")=="predicted" and r.get("arrivals")
                                  else "pending" if r.get("status")=="refresh_pending" else "error")
                            status=r["status"] if mode!="error" or r.get("status")=="target_changed" else "source_error"
                            items.append(dict(r,status=status,reference_mode=mode,historical_reference=None,
                                              history_status="error",live_source_status="error" if live_failed else "ok"))
                else:run,items=catalogue.references(keys,clock())
                self.reply(200,{"run_id":run,"publication":"disabled","items":items})
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,RuntimeError,http.client.HTTPException):
                self.reply(503,{"status":"candidate_unavailable","publication":"disabled"})
        def do_POST(self):self.reply(405,{"status":"read_only"})
        def do_PUT(self):self.do_POST()
        def do_PATCH(self):self.do_POST()
        def do_DELETE(self):self.do_POST()
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("business","analysis","legacy"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--port",type=int,default=18766)
    p.add_argument("--live-port",type=int)
    p.add_argument("--multi-day",action="store_true",help="use prior seven days of matched official observations")
    p.add_argument("--origin-index",type=Path,help="audited historical plan index; origin_day only")
    p.add_argument("--estimate-file",type=Path,help="optional daily historical estimate JSON; never calls live source")
    a=p.parse_args()
    if not 1024<=a.port<=65535 or (a.live_port is not None and (not 1024<=a.live_port<=65535 or a.port==a.live_port)):
        p.error("invalid port")
    c=Catalogue(a.business,a.analysis,a.legacy,multi_day=a.multi_day,origin_index=a.origin_index)
    # Load history lazily; missing or corrupt snapshots must not prevent startup.
    live=(lambda keys:fetch_live(a.live_port,keys)) if a.live_port else None
    with ThreadingHTTPServer(("127.0.0.1",a.port),handler(c,live,estimate_file=a.estimate_file)) as server:server.serve_forever()
if __name__=="__main__":main()
