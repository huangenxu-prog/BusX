"""Read-only comparison of candidate directions with existing App static catalogue.

Official parent line identity and complete ordered physical IDs must agree.
No mapping approval, no changes to either database or the live provider.
"""
import argparse
import json
import sqlite3
from collections import defaultdict,Counter
from contextlib import closing
from pathlib import Path
from business_query import metadata
from reconcile import norm
from analyze import atomic_json

def review(candidate,legacy):
    meta=metadata(candidate)
    retired=set()
    if legacy.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='busx_retired_segments'").fetchone():
        retired={r[0] for r in legacy.execute("SELECT id FROM busx_retired_segments")}
    segments=defaultdict(list)
    for sid,lid,o,d in legacy.execute("""SELECT s.id,l.official_id,s.start_name,s.end_name
              FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id"""):
        if sid not in retired and lid is not None:segments[str(lid)].append((sid,o,d))
    stops=defaultdict(list)
    for sid,pos,station,oid in legacy.execute("""SELECT r.segment_id,r.position,r.station_id,s.official_id
              FROM busx_route_stops r LEFT JOIN busx_stations s ON s.id=r.station_id
              ORDER BY r.segment_id,r.position"""):
        stops[sid].append((pos,station,str(oid) if oid is not None else ""))
    out=[]
    claims=defaultdict(list)
    for did,lid,o,d in candidate.execute("SELECT id,official_id,origin,destination FROM directions ORDER BY id"):
        sequence=list(candidate.execute("""SELECT position,physical_source_id FROM stops
              WHERE direction_id=? ORDER BY position""",(did,)))
        row={"direction_id":did,"official_line_id":lid,"origin":o,"destination":d,"matches":[]}
        if len(sequence)<2 or [p for p,_ in sequence]!=list(range(1,len(sequence)+1)) or any(not x or x in ("0","999") for _,x in sequence):
            row["status"]="invalid_candidate_sequence"
        else:
            parents=segments[str(lid)]
            for sid,start,end in parents:
                existing=stops[sid]
                if [(p,oid) for p,_,oid in existing]!=sequence:continue
                # Exact identities plus normalized endpoints, not route names.
                if (norm(start),norm(end))!=(norm(o),norm(d)):continue
                row["matches"].append({"segment_id":sid,"positions":[{"position":p,"station_id":station,"official_station_id":oid} for p,station,oid in existing]})
            for match in row["matches"]:claims[match["segment_id"]].append(row)
            if len(row["matches"])==1:
                row["status"]="unique_candidate"
            elif row["matches"]:row["status"]="ambiguous"
            elif not parents:row["status"]="missing_parent"
            elif not any(stops[x[0]] for x in parents):row["status"]="missing_legacy_sequence"
            else:row["status"]="sequence_or_endpoint_mismatch"
        out.append(row)
    for rows in claims.values():
        if len(rows)>1:
            for row in rows:
                if row["status"]=="unique_candidate":row["status"]="competing_direction"
    return {"status":"mapping_review_only","publication":"disabled",
            "line_snapshot":meta["line_snapshot"],"relation_snapshot":meta["relation_snapshot"],
            "counts":dict(Counter(r["status"] for r in out)),
            "matched_stop_occurrences":sum(len(r["matches"][0]["positions"]) for r in out if r["status"]=="unique_candidate"),
            "directions":out}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("candidate","legacy","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    inputs=[a.candidate.resolve(strict=True),a.legacy.resolve(strict=True)]
    if inputs[0]==inputs[1] or a.output.exists() or a.output.resolve() in inputs:p.error("separate inputs and new output required")
    with closing(sqlite3.connect(inputs[0].as_uri()+"?mode=ro",uri=True)) as c, closing(sqlite3.connect(inputs[1].as_uri()+"?mode=ro",uri=True)) as l:
        c.execute("BEGIN");l.execute("BEGIN")
        result=review(c,l)
    atomic_json(a.output,result)
    print(json.dumps({k:v for k,v in result.items() if k!="directions"},ensure_ascii=False))
if __name__=="__main__":main()
