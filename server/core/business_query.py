"""Read-only query contract for the isolated candidate business catalogue."""
import argparse
import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path

def metadata(c):
    result={k:json.loads(v) for k,v in c.execute("SELECT key,value FROM metadata")}
    if result.get("status")!="candidate_only" or result.get("publication")!="disabled":
        raise ValueError("unexpected catalogue status")
    return result

def search(c,label):
    metadata(c)
    if not label.strip():raise ValueError("route label required")
    return [dict(zip(("id","official_id","label","origin","destination","event_direction","method"),r))
        for r in c.execute("SELECT id,official_id,label,origin,destination,event_direction,method FROM directions WHERE label=? ORDER BY origin,destination,event_direction",(label.strip(),))]

def detail(c,did):
    metadata(c)
    row=c.execute("SELECT id,official_id,label,origin,destination,event_direction,method FROM directions WHERE id=?",(did,)).fetchone()
    if not row:return None
    result=dict(zip(("id","official_id","label","origin","destination","event_direction","method"),row))
    result["stops"]=[dict(zip(("position","event_station_id","physical_source_id","label"),s))
        for s in c.execute("SELECT position,event_station_id,physical_source_id,label FROM stops WHERE direction_id=? ORDER BY position",(did,))]
    result["status"]="candidate_only"
    return result

def observations(c,did,position,day):
    meta=metadata(c)
    day=dt.date.fromisoformat(day).isoformat()
    if not meta["start"]<=day<meta["end_exclusive"]:raise ValueError("date outside snapshot")
    if type(position) is not int or position<1:raise ValueError("invalid stop position")
    if not c.execute("SELECT 1 FROM stops WHERE direction_id=? AND position=?",(did,position)).fetchone():
        return {"status":"unknown_stop","samples":[]}
    rows=c.execute("""SELECT o.observed_at,o.event_type FROM observations o
       JOIN journeys j ON j.id=o.journey_id
       WHERE j.direction_id=? AND j.sample_date=? AND o.position=?
       ORDER BY o.observed_at,o.event_type""",(did,day,position)).fetchall()
    return {"status":"candidate_only" if rows else "no_observations","date":day,
            "coverage":"unverified","samples":[{"observed_at":t,"event_type":k} for t,k in rows]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("status")
    q=sub.add_parser("search");q.add_argument("label")
    q=sub.add_parser("detail");q.add_argument("direction")
    q=sub.add_parser("observations");q.add_argument("direction");q.add_argument("position",type=int);q.add_argument("date")
    a=p.parse_args()
    with closing(sqlite3.connect(a.db.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as c:
        if a.command=="status":out=metadata(c)
        elif a.command=="search":out=search(c,a.label)
        elif a.command=="detail":out=detail(c,a.direction)
        else:out=observations(c,a.direction,a.position,a.date)
    print(json.dumps(out,ensure_ascii=False))

if __name__=="__main__":main()
