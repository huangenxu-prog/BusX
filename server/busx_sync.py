#!/usr/bin/env python3
"""Refresh explicitly selected route details via the local service.
No default bulk crawl, no live vehicle persistence, no automatic activation.
"""
import argparse
import json
import sqlite3
import time
import re
import urllib.request
import urllib.parse
from pathlib import Path
from contextlib import closing
from busx_fusion import norm

MAX_BYTES = 4_000_000
TTL = 86400

def validate(lid, d):
    line=d["line"]
    stations=d["stations"]
    if not isinstance(stations,list) or not 1<=len(stations)<=1000:
        raise ValueError("station count")
    if str(line["lineId"])!=lid:
        raise ValueError("source id mismatch")
    normal=[s for s in stations if str(s["order"])!="999"]
    if not normal or [str(s["order"]) for s in normal]!=[str(i) for i in range(1,len(normal)+1)]:
        raise ValueError("station order")
    if int(line["stationsNum"])!=len(normal):
        raise ValueError("declared station count")
    if norm(normal[0]["sn"])!=norm(line["startSn"]) or norm(normal[-1]["sn"])!=norm(line["endSn"]):
        raise ValueError("endpoint mismatch")
    if any(not s.get("sId") or not norm(s.get("sn")) for s in stations):
        raise ValueError("station identity")
    return {"line":line,"stations":stations,"reverseDirection":d.get("reverseDirection")}

def fetch(lid):
    url="http://127.0.0.1:8787/v1/lines/detail?"+urllib.parse.urlencode({"city_id":"044","line_id":lid})
    with urllib.request.urlopen(url,timeout=20) as r:
        raw=r.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES: raise ValueError("response too large")
    return validate(lid,json.loads(raw))

def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS busx_sync_state(
        source_id TEXT PRIMARY KEY, fetched_at INTEGER NOT NULL,
        status TEXT NOT NULL)""")
    c.commit()

def sync(c, ids, getter=fetch, now=time.time, wait=time.sleep, ttl=TTL):
    init(c)
    stats={"updated":0,"cached":0,"stopped":False}
    for lid in ids:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",lid):
            raise ValueError("invalid source id")
        if not c.execute("SELECT 1 FROM realtime_lines WHERE line_id=?",(lid,)).fetchone():
            raise ValueError("unknown source id: "+lid)
    attempted=False
    for lid in ids:
        row=c.execute("""SELECT s.fetched_at FROM busx_sync_state s
            JOIN verified_routes v ON v.realtime_line_id=s.source_id
            WHERE s.source_id=? AND s.status='ok'""",(lid,)).fetchone()
        if row and 0<=now()-row[0]<ttl:
            stats["cached"]+=1
            continue
        if attempted: wait(5)
        attempted=True
        try:
            d=validate(lid,getter(lid))
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as e:
            stats.update(stopped=True,failed_id=lid,error_type=type(e).__name__)
            break
        with c:
            c.execute("""INSERT INTO verified_routes VALUES(?,?,?,?)
                ON CONFLICT(realtime_line_id) DO UPDATE SET
                station_count=excluded.station_count,status=excluded.status,payload=excluded.payload""",
                (lid,len(d["stations"]),"pending_validation",json.dumps(d,ensure_ascii=False)))
            c.execute("""INSERT INTO busx_sync_state VALUES(?,?,'ok')
                ON CONFLICT(source_id) DO UPDATE SET fetched_at=excluded.fetched_at,status='ok'""",
                (lid,int(now())))
            # A refreshed snapshot invalidates previous audit candidates, if present.
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='busx_reconciliation_candidates'").fetchone():
                c.execute("DELETE FROM busx_reconciliation_candidates WHERE source_id=?",(lid,))
        stats["updated"]+=1
    return stats

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--line-id",action="append",required=True)
    p.add_argument("--authorized",action="store_true",help="confirm permission for selected upstream requests")
    args=p.parse_args()
    ids=list(dict.fromkeys(args.line_id))
    if not args.authorized or len(ids)>10:
        p.error("explicit authorization and at most 10 selected directions required")
    path=Path(args.db).resolve()
    if not path.is_file(): p.error("database missing")
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=5)) as c:
        print(json.dumps(sync(c,ids),ensure_ascii=False))

if __name__=="__main__":
    main()
