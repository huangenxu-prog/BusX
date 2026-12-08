"""Reversible display-only roster. No provider requests or catalogue mutations."""
import argparse
import datetime as dt
import json
import os
import sqlite3
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE=ZoneInfo("Asia/Shanghai")
DB=Path("/opt/busx-fusion/busx_staging.sqlite3")
SOURCES=[Path("/opt/busx-data/city_events.db"),Path("/opt/busx-data/city_events_backfill.db"),Path("/opt/busx-core/data/city_events.db")]
STATE=Path("/opt/busx-display-roster/roster.json")

def ro(p):
    return sqlite3.connect(p.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=10)

def days_from_db(p,start,end):
    out={}
    with closing(ro(p)) as c:
        c.execute("BEGIN")
        for day,n,lines,lo,hi in c.execute("""SELECT substr(event_time,1,10),count(*),count(DISTINCT line_id),
           min(event_time),max(event_time) FROM events WHERE event_time>=? AND event_time<? GROUP BY 1""",(start,end)):
            out[day]={"records":n,"line_count":lines,"first":lo,"last":hi,"ids":[]}
        for day,lid in c.execute("""SELECT DISTINCT substr(event_time,1,10),line_id FROM events
            WHERE event_time>=? AND event_time<?""",(start,end)):
            if lid and str(lid) not in ("0","999"):out[day]["ids"].append(str(lid))
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_conflicts'").fetchone():
            for raw, in c.execute("SELECT payload FROM event_conflicts WHERE event_time>=? AND event_time<?",(start,end)):
                row=json.loads(raw)
                day=row[3][:10]
                if row[1]:
                    d=out.setdefault(day,{"records":0,"line_count":0,"first":None,"last":None,"ids":[]})
                    d["ids"].append(str(row[1]))
    return out

def merge_day(a,b):
    return {"records":max(a.get("records",0),b["records"]),"line_count":max(a.get("line_count",0),b["line_count"]),
       "first":min((x for x in (a.get("first"),b["first"]) if x),default=None),
       "last":max((x for x in (a.get("last"),b["last"]) if x),default=None),
       "ids":sorted(set(a.get("ids",[]))|set(b["ids"]))}

def good(d):
    if not d or d["records"]<100000 or d["line_count"]<200 or not d["first"] or not d["last"]:return False
    return (dt.datetime.fromisoformat(d["last"])-dt.datetime.fromisoformat(d["first"])).total_seconds()>=12*3600

def decide(rows,days,today,previous,approved=None):
    window=[]
    for i in range(1,8):
        day=(today-dt.timedelta(days=i)).isoformat()
        if not good(days.get(day)):break
        window.append(day)
    active=set()
    # Today's observations can restore a route immediately on the next update.
    for d in days.values():active.update(d["ids"])
    current={sid for sid,lid in rows}
    old=set(previous)&current
    recovered={sid for sid,lid in rows if lid in active}
    if len(window)>=4:
        observed=set(days.get(today.isoformat(),{}).get("ids",[]))
        for day in window:observed.update(days[day]["ids"])
        hidden={sid for sid,lid in rows if lid and lid not in ("0","999") and lid not in observed}
        # Earlier retained observations outside the accepted window are not proof of current operation.
        if approved is not None:hidden &= approved
        mode="rolling"
    else:
        if approved is not None:raise ValueError("initial four-day coverage threshold not met")
        hidden=old-recovered
        mode="hold_previous_restore_only"
    return sorted(hidden),window,mode

def refresh(state,initial=None):
    today=dt.datetime.now(ZONE).date()
    start=(today-dt.timedelta(days=7)).isoformat()
    end=(today+dt.timedelta(days=1)).isoformat()
    prev=json.loads(state.read_text()) if state.exists() else {}
    if not prev and initial is None:raise ValueError("initial reviewed report required")
    if initial is not None and prev:raise ValueError("roster already exists")
    days={k:v for k,v in prev.get("days",{}).items() if start<=k<end}
    source_errors=[]
    for p in SOURCES:
        if not p.is_file():
            if p==SOURCES[-1]:source_errors.append(str(p))
            continue
        try:
            for day,d in days_from_db(p,start,end).items():days[day]=merge_day(days.get(day,{}),d)
        except (OSError,sqlite3.Error,ValueError,IndexError,TypeError):
            source_errors.append(str(p))
    with closing(ro(DB)) as c:
        c.execute("BEGIN")
        retired={str(x[0]) for x in c.execute("SELECT id FROM busx_retired_segments")} if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_retired_segments'").fetchone() else set()
        rows=[(str(s),str(l or "")) for s,l in c.execute("""SELECT s.id,l.official_id FROM busx_segments s
            JOIN busx_lines l ON l.id=s.line_id""") if str(s) not in retired]
    if not rows:raise ValueError("empty catalogue")
    approved=None
    if initial is not None:
        report=json.loads(initial.read_text())
        if report["publication"]!="disabled" or report["zero_parent_directions"]!=len(report["candidates"]):
            raise ValueError("unexpected review report")
        index=dict(rows)
        for r in report["candidates"]:
            if r["status"]!="zero_parent_events_review" or index.get(r["segment_id"])!=r["official_line_id"]:
                raise ValueError("review identity changed: "+r["segment_id"])
        approved={r["segment_id"] for r in report["candidates"]}
        if source_errors:raise ValueError("source read error: "+str(source_errors))
    hidden,window,mode=decide(rows,days,today,prev.get("hidden",[]),approved)
    # No new hides when a required source is missing or a source read failed.
    if source_errors:
        old=set(prev.get("hidden",[]))
        active={lid for d in days.values() for lid in d["ids"]}
        hidden=sorted(sid for sid,lid in rows if sid in old and lid not in active)
        mode="hold_previous_restore_only"
    if len(hidden)>=len(rows):raise ValueError("refusing empty display catalogue")
    data={"schema":1,"date":today.isoformat(),"updated_at":dt.datetime.now(ZONE).isoformat(),
          "mode":mode,"window":window,"hidden":hidden,"directions":len(rows),"days":days,"source_errors":source_errors}
    state.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=state.parent,prefix=".roster-")
    try:
        with os.fdopen(fd,"w") as f:json.dump(data,f,ensure_ascii=False,separators=(",",":"));f.flush();os.fsync(f.fileno())
        os.chmod(tmp,0o644)
        os.replace(tmp,state)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print(json.dumps({"status":mode,"window":window,"directions":len(rows),"visible":len(rows)-len(hidden),
         "hidden":len(hidden),"restored":len(set(prev.get("hidden",[]))-set(hidden)),"source_errors":source_errors},ensure_ascii=False),flush=True)

def self_test():
    t=dt.date(2026,12,8)
    d={"records":200000,"line_count":250,"first":"2026-12-01 05:00:00","last":"2026-12-01 23:00:00","ids":["A"]}
    days={(t-dt.timedelta(days=i)).isoformat():dict(d) for i in range(1,5)}
    rows=[("a","A"),("b","B"),("c","C")]
    assert decide(rows,days,t,[],{"b","c"})[0]==["b","c"]
    days[t.isoformat()]=dict(d,ids=["B"])
    assert decide(rows,days,t,["b","c"])[0]==["c"]
    days.pop((t-dt.timedelta(days=1)).isoformat())
    assert decide(rows,days,t,["b","c"])[0]==["c"]
    print("ROSTER_POLICY_TEST_OK")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state",type=Path,default=STATE)
    p.add_argument("--initial",type=Path)
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:self_test()
    else:refresh(a.state,a.initial)
