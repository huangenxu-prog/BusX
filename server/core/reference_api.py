"""Read-only compatibility service. No upstream calls or live adapter dependency."""
import argparse
import datetime as dt
import json
import re
import sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from contextlib import closing
from catalog import read_reference

def handler(db):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status=404;payload={"error":"no verified reference"}
            try:
                u=urlsplit(self.path)
                with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True,timeout=10)) as c:
                    if u.path=="/health":
                        revision=c.execute("SELECT revision FROM publication WHERE singleton=1").fetchone()
                        status=200 if revision else 503
                        payload={"ready":bool(revision),"revision":revision[0] if revision else None,
                          "mapped_directions":c.execute("SELECT count(*) FROM direction_sources").fetchone()[0],
                          "published_samples":c.execute("SELECT count(*) FROM departure_samples").fetchone()[0]}
                    else:
                        m=re.fullmatch(r"/v1/departure-references/([A-Za-z0-9_.-]{1,128})",u.path)
                        if m:
                            values=parse_qs(u.query).get("date",[])
                            if len(values)!=1 or dt.date.fromisoformat(values[0]).isoformat()!=values[0]:
                                raise ValueError("invalid date")
                            value=read_reference(c,"chelaile",m[1],values[0])
                            if value:status=200;payload=value
            except ValueError:
                status=400;payload={"error":"invalid request"}
            except sqlite3.Error:
                status=503;payload={"error":"reference unavailable"}
            body=json.dumps(payload,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--port",type=int,default=8792)
    a=p.parse_args()
    if not a.db.is_file():p.error("database missing")
    ThreadingHTTPServer(("127.0.0.1",a.port),handler(a.db)).serve_forever()

if __name__=="__main__":main()
