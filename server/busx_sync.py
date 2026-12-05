#!/usr/bin/env python3
"""Refresh explicitly selected route details via the local service.
No default bulk crawl, no live vehicle persistence, no automatic activation.
"""
from busx_maintenance import writer_lock
import argparse
from http.client import HTTPException
import json
import sqlite3
import time
import re
import urllib.request
import urllib.parse
from pathlib import Path
from contextlib import closing
from busx_detail import validate

MAX_BYTES = 4_000_000
TTL = 86400

def identity(d):
    line=d["line"]
    reverse=d.get("reverseDirection") or ""
    if isinstance(reverse,dict):
        reverse=reverse.get("lineId","")
    line_keys=("lineId","name","direction","startSn","endSn","stationsNum")
    stop_keys=("order","sId","sn","physicalStId","wgsLat","wgsLng")
    return {"line":[str(line.get(k,"")) for k in line_keys],
            "stops":[[str(s.get(k,"")) for k in stop_keys] for s in d["stations"]],
            "reverse":str(reverse)}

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
        before=c.execute("SELECT payload FROM verified_routes WHERE realtime_line_id=?",(lid,)).fetchone()
        try:
            d=validate(lid,getter(lid))
            identity(d)
        except (HTTPException,OSError, ValueError, KeyError, TypeError, OverflowError, AttributeError) as e:
            stats.update(stopped=True,failed_id=lid,error_type=type(e).__name__)
            break
        with c:
            c.execute("BEGIN IMMEDIATE")
            latest=c.execute("SELECT payload,status FROM verified_routes WHERE realtime_line_id=?",(lid,)).fetchone()
            if (latest[0] if latest else None)!=(before[0] if before else None):
                stats.update(stopped=True,failed_id=lid,error_type="concurrent_update")
                break
            same=False
            if latest:
                try:
                    same=identity(json.loads(latest[0]))==identity(d)
                except (TypeError, KeyError, ValueError, AttributeError):
                    pass
            status=latest[1] if same else "pending_validation"
            if not same:
                c.execute("""CREATE TABLE IF NOT EXISTS busx_detail_history(
                    event INTEGER PRIMARY KEY,source_id TEXT NOT NULL,updated_at INTEGER NOT NULL,
                    previous_identity TEXT,next_identity TEXT NOT NULL)""")
                try:
                    previous=identity(json.loads(latest[0])) if latest else None
                except (ValueError,TypeError,KeyError,AttributeError):
                    previous={"invalid_previous_payload":latest[0]}
                c.execute("""INSERT INTO busx_detail_history
                    (source_id,updated_at,previous_identity,next_identity) VALUES(?,?,?,?)""",
                    (lid,int(now()),json.dumps(previous,ensure_ascii=False),json.dumps(identity(d),ensure_ascii=False)))
            if latest and not same:
                c.execute("""CREATE TABLE IF NOT EXISTS busx_stop_recheck(
                    source_id TEXT,position INTEGER,PRIMARY KEY(source_id,position))""")
                c.executemany("INSERT OR IGNORE INTO busx_stop_recheck VALUES(?,?)",
                              ((lid,int(s["order"])) for s in d["stations"]))
                c.execute("""UPDATE busx_source_mapping SET status='pending_validation'
                    WHERE entity_type='segment' AND source='chelaile' AND source_id=?
                    AND status='verified'""",(lid,))
            c.execute("""INSERT INTO verified_routes VALUES(?,?,?,?)
                ON CONFLICT(realtime_line_id) DO UPDATE SET
                station_count=excluded.station_count,status=excluded.status,payload=excluded.payload""",
                (lid,len(d["stations"]),status,json.dumps(d,ensure_ascii=False)))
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
    with writer_lock(path), closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=5)) as c:
        result=sync(c,ids)
        print(json.dumps(result,ensure_ascii=False))
        if result["stopped"]:
            raise SystemExit(2)

if __name__=="__main__":
    main()
