#!/usr/bin/env python3
"""Read-only coverage audit. Never invent a station order or activate a route."""
import argparse
import json
import sqlite3
from pathlib import Path
from collections import Counter, defaultdict
from contextlib import closing
from busx_fusion import norm

def integer(value):
    try: return int(str(value))
    except (TypeError,ValueError): return None

def audit(c):
    stations={str(oid):(bid,norm(name)) for oid,bid,name in c.execute(
        "SELECT official_id,id,name FROM busx_stations WHERE official_id IS NOT NULL")}
    existing={r[0] for r in c.execute("SELECT DISTINCT segment_id FROM busx_route_stops")}
    groups=defaultdict(list)
    for oid,raw in c.execute("SELECT segment_id,payload FROM official_relations"):
        groups[str(oid)].append(json.loads(raw))
    results=[]
    for bid,oid,name,start,end in c.execute("""SELECT s.id,s.official_id,l.name,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id ORDER BY s.id"""):
        if bid in existing: continue
        records=groups.get(str(oid),[])
        row={"segment_id":bid,"official_id":oid,"name":name,"relation_rows":len(records)}
        if not records:
            row["status"]="no_relations"
            results.append(row)
            continue
        flags=set()
        orders=defaultdict(set)
        for r in records:
            n=integer(r.get("station_number"))
            sid=str(r.get("station_id") or "")
            sn=norm(r.get("station_name"))
            if n is None or n<=0 or n==999:
                flags.add("invalid_order")
                continue
            orders[n].add((sid,sn))
            if sid not in stations: flags.add("missing_station")
            elif not sn or stations[sid][1]!=sn: flags.add("station_name_conflict")
        if any(len(g)!=1 for g in orders.values()): flags.add("order_conflict")
        if not orders or set(orders)!=set(range(1,len(orders)+1)): flags.add("noncontinuous")
        row["distinct_positions"]=len(orders)
        row["conflict_positions"]=sum(len(g)>1 for g in orders.values())
        if not flags and len(orders)>=2:
            ordered=[next(iter(orders[n])) for n in sorted(orders)]
            a,b=ordered[0][1],ordered[-1][1]
            x,y=norm(start),norm(end)
            if a==b or x==y: flags.add("loop_review")
            elif not x or not y or (a,b) not in ((x,y),(y,x)):
                flags.add("endpoint_conflict")
            else:
                row["endpoint_orientation"]="forward" if (a,b)==(x,y) else "metadata_reversed"
                row["actual_start"]=a
                row["actual_end"]=b
                row["station_count"]=len(ordered)
        elif len(orders)<2: flags.add("insufficient_stops")
        row["flags"]=sorted(flags)
        row["status"]="review_required" if flags else "offline_candidate"
        results.append(row)
    summary=Counter(r["status"] for r in results)
    reasons=Counter(f for r in results for f in r.get("flags",[]))
    return {"total_segments":c.execute("SELECT COUNT(*) FROM busx_segments").fetchone()[0],
            "existing_segments":len(existing),"missing_segments":len(results),
            "status":dict(summary),"reason_counts":dict(reasons),"results":results}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--report",help="optional audit JSON output file")
    a=p.parse_args()
    path=Path(a.db).resolve()
    if not path.is_file(): p.error("database missing")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        report=audit(c)
    if a.report:
        out=Path(a.report).resolve()
        if out.exists(): p.error("report already exists")
        with out.open("x",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k!="results"},ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
