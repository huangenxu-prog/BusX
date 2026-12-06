"""Loopback-only candidate catalogue HTTP service. No live provider calls."""
import argparse
import json
import re
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from business_query import metadata,search,detail,observations
from yesterday_reference import reference

def latest(root):
    root=Path(root).resolve(strict=True)
    pointer=json.loads((root/"latest.json").read_text())
    name=pointer["database"]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9a-f]{32}-[0-9a-f]{32}\.db",name):
        raise ValueError("invalid snapshot filename")
    path=(root/name).resolve(strict=True)
    if path.parent!=root:raise ValueError("snapshot outside root")
    return path,pointer

def dispatch(c,path,params):
    if path=="/v1/status" and not params:return 200,metadata(c)
    if path=="/v1/routes/search" and set(params)=={"label"}:
        return 200,{"status":"candidate_only","routes":search(c,params["label"])}
    match=re.fullmatch(r"/v1/directions/([a-f0-9]{64})",path)
    if match and not params:
        result=detail(c,match[1])
        return (200,result) if result is not None else (404,{"status":"unknown_direction"})
    match=re.fullmatch(r"/v1/directions/([a-f0-9]{64})/stops/([0-9]{1,5})/observations",path)
    if match and set(params)=={"date"}:
        result=observations(c,match[1],int(match[2]),params["date"])
        return (404 if result["status"]=="unknown_stop" else 200),result
    match=re.fullmatch(r"/v1/directions/([a-f0-9]{64})/stops/([0-9]{1,5})/yesterday-reference",path)
    if match and set(params)=={"date"}:
        result=reference(c,match[1],int(match[2]),params["date"])
        return (404 if result["status"]=="unknown_stop" else 200),result
    return 404,{"status":"unknown_endpoint"}

def handler(root):
    class Handler(BaseHTTPRequestHandler):
        def reply(self,code,data):
            raw=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            try:
                u=urlsplit(self.path)
                q=parse_qs(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=4)
                if any(len(v)!=1 for v in q.values()):raise ValueError("duplicate query")
                params={k:v[0] for k,v in q.items()}
            except ValueError:
                self.reply(400,{"status":"invalid_request"});return
            try:
                path,pointer=latest(root)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as c:
                    c.execute("BEGIN")
                    meta=metadata(c)
                    if any(meta.get(k)!=pointer.get(k) for k in ("start","end_exclusive","line_snapshot","relation_snapshot","counts")):
                        raise RuntimeError("snapshot metadata mismatch")
                    try:code,data=dispatch(c,u.path,params)
                    except ValueError:code,data=400,{"status":"invalid_request"}
                if isinstance(data,dict):data=dict(data,run_id=pointer["run_id"],publication="disabled")
            except (OSError,ValueError,KeyError,sqlite3.Error,RuntimeError):
                code,data=503,{"status":"candidate_unavailable"}
            self.reply(code,data)
        def do_POST(self):self.reply(405,{"status":"read_only"})
        def do_PUT(self):self.do_POST()
        def do_DELETE(self):self.do_POST()
        def do_PATCH(self):self.do_POST()
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--port",type=int,default=18765)
    a=p.parse_args()
    if not 1024<=a.port<=65535:p.error("invalid port")
    with ThreadingHTTPServer(("127.0.0.1",a.port),handler(a.root)) as server:
        server.serve_forever()
if __name__=="__main__":main()
