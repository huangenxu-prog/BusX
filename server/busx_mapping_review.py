#!/usr/bin/env python3
"""Read-only review plan. Never approves a route or physical stop."""
import argparse
import json
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from busx_fusion import reconcile, approval_matches

def conflicts(forward,reverse,a,b):
    return bool(forward[a]-{b} or reverse[b]-{a})

def plan(c):
    verified=defaultdict(lambda:defaultdict(set))
    inverse=defaultdict(lambda:defaultdict(set))
    for kind,bid,source in c.execute("""SELECT entity_type,busx_id,source_id
            FROM busx_source_mapping WHERE source='chelaile' AND status='verified'"""):
        verified[kind][bid].add(source)
        inverse[kind][source].add(bid)
    static=defaultdict(list)
    for sid,pos,station in c.execute("""SELECT segment_id,position,station_id
            FROM busx_route_stops ORDER BY segment_id,position"""):
        static[sid].append((pos,station))
    route_approvals={(sid,source):json.loads(raw or "{}")
        for sid,source,raw in c.execute("""SELECT busx_id,source_id,payload FROM busx_source_mapping
        WHERE entity_type='segment' AND source='chelaile' AND status='verified'""")}
    verified_snapshots={row[0] for row in c.execute("SELECT realtime_line_id FROM verified_routes WHERE status='verified'")}
    routes=list(reconcile(c))
    claims=Counter(r["candidate_segment_id"] for r in routes if r.get("candidate_segment_id"))
    ready=[]
    blocked=[]
    for r in routes:
        source=r["source_id"]
        sid=r.get("candidate_segment_id")
        if not sid:
            blocked.append(dict(source_id=source,reason="no_unique_sequence"))
            continue
        m=next(m for m in r["matches"] if m["segment_id"]==sid)
        positions=m["positions"]
        reason=None
        if claims[sid]!=1:
            reason="competing_source"
        elif static[sid]!=[(p["order"],p["busx_station_id"]) for p in positions]:
            reason="static_sequence_differs"
        elif conflicts(verified["segment"],inverse["segment"],sid,source):
            reason="verified_direction_conflict"
        elif source in verified["segment"][sid] and (source not in verified_snapshots or not approval_matches(route_approvals[sid,source],positions)):
            reason="existing_direction_evidence_changed"
        if reason:
            blocked.append(dict(source_id=source,segment_id=sid,reason=reason))
            continue
        ready.append(dict(segment_id=sid,source_id=source,positions=positions,
                          status="existing_mapping" if source in verified["segment"][sid] else "review_candidate"))
    forward=defaultdict(set)
    reverse=defaultdict(set)
    # Include even coordinate-review positions when detecting identity conflicts.
    for r in ready:
        for p in r["positions"]:
            a,b=p["busx_station_id"],p["physical_station_id"]
            if b:
                forward[a].add(b)
                reverse[b].add(a)
    stop_counts=Counter()
    unique=set()
    for r in ready:
        for p in r["positions"]:
            a,b=p["busx_station_id"],p["physical_station_id"]
            if not b:
                status="missing_physical_identity"
            elif p["coordinate_status"]!="within_30m":
                status="coordinate_review"
            elif conflicts(verified["station_physical"],inverse["station_physical"],a,b):
                status="verified_stop_conflict"
            elif conflicts(forward,reverse,a,b):
                status="candidate_stop_conflict"
            elif b in verified["station_physical"][a]:
                status="existing_mapping"
            else:
                status="review_candidate"
                unique.add((a,b))
            p["review_status"]=status
            stop_counts[status]+=1
    return dict(identity_basis="physicalStId",direction_counts=dict(Counter(r["status"] for r in ready)),
                blocked_counts=dict(Counter(r["reason"] for r in blocked)),
                stop_occurrence_counts=dict(stop_counts),
                unique_new_stop_pairs=len(unique),directions=ready,blocked=blocked,
                publication_allowed=False)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--report",required=True,type=Path)
    a=p.parse_args()
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        result=plan(c)
        c.rollback()
    with a.report.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k not in ("directions","blocked")},ensure_ascii=False,indent=2))
    print("REPORT:",a.report)

if __name__=="__main__":
    main()
