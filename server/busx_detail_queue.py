"""Independent bounded missing-detail acquisition using the existing authorized adapter.
No catalogue approval, no change to existing detail snapshots, no extra live polling.
Stop on upstream failure; operator must inspect before resuming.
"""
import argparse
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from busx_maintenance import writer_lock
from busx_sync import sync

def missing_ids(c):
    return {str(r[0]) for r in c.execute("""SELECT DISTINCT l.line_id FROM realtime_lines l
        WHERE l.line_id IS NOT NULL AND NOT EXISTS
        (SELECT 1 FROM verified_routes v WHERE v.realtime_line_id=l.line_id)""")}

def select_batch(c,limit=10):
    if not 1<=limit<=10:raise ValueError("batch limit")
    missing=missing_ids(c)
    valid={sid for sid in missing if re.fullmatch(r"[A-Za-z0-9_-]{1,100}",sid) and sid not in ("0","999")}
    # Prefer uniquely claimed directions in the existing source candidate map
    # that could repair an empty official sequence; this is priority, not approval.
    rows=c.execute("""SELECT DISTINCT m.official_segment_id,m.realtime_line_id
        FROM line_mapping m WHERE m.status='candidate'""").fetchall()
    by_official={};by_source={}
    for oid,source in rows:
        by_official.setdefault(oid,set()).add(source)
        by_source.setdefault(source,set()).add(oid)
    empty={r[0] for r in c.execute("""SELECT s.official_id FROM busx_segments s
        WHERE NOT EXISTS (SELECT 1 FROM busx_route_stops p WHERE p.segment_id=s.id)""")}
    priority={next(iter(by_official[oid])) for oid in empty
              if len(by_official.get(oid,set()))==1
              and len(by_source[next(iter(by_official[oid]))])==1} & valid
    return sorted(priority)[:limit]+sorted(valid-priority)[:max(0,limit-len(priority))],len(missing),len(missing-valid)

def run_batch(c,halt,runner=sync,limit=10):
    halt=Path(halt)
    if halt.exists():
        return {"status":"paused_for_review","halt_file":str(halt)}
    ids,before,invalid=select_batch(c,limit)
    if not ids:return {"status":"complete" if not before else "invalid_ids_require_review","remaining":before,"invalid_ids":invalid}
    result=runner(c,ids)
    remaining=len(missing_ids(c))
    out={"status":"stopped" if result["stopped"] else "batch_complete","selected":ids,
         "remaining_before":before,"remaining":remaining,"invalid_ids":invalid,**result}
    if result["stopped"]:
        # Durable global pause, including HTTP 429/503 or invalid responses.
        # Never retry a rejected request automatically or rotate identities.
        with halt.open("x",encoding="utf-8") as f:json.dump(out,f,ensure_ascii=False,indent=2)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--halt-file",required=True,type=Path)
    p.add_argument("--authorized",action="store_true")
    p.add_argument("--limit",type=int,default=10)
    a=p.parse_args()
    if not a.authorized or not 1<=a.limit<=10:p.error("authorized access and batch size 1..10 required")
    path=a.db.resolve(strict=True)
    a.halt_file.parent.mkdir(parents=True,exist_ok=True)
    with writer_lock(path), closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=5)) as c:
        result=run_batch(c,a.halt_file,limit=a.limit)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    if result["status"]=="stopped":raise SystemExit(2)
if __name__=="__main__":main()
