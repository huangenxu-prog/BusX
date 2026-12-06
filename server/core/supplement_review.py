"""Read-only missing-sequence and discrepancy diagnostics, never writes legacy DB."""
import argparse
import json
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from app_mapping import review
from reconcile import norm
from analyze import atomic_json

def diagnose(candidate,legacy):
    base=review(candidate,legacy)
    retired=set()
    if legacy.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='busx_retired_segments'").fetchone():
        retired={x[0] for x in legacy.execute("SELECT id FROM busx_retired_segments")}
    parents=defaultdict(list)
    for sid,lid,o,d in legacy.execute("""SELECT s.id,l.official_id,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id"""):
        if sid not in retired and lid is not None:parents[str(lid)].append((sid,o,d))
    physical=defaultdict(set)
    for sid,oid in legacy.execute("SELECT id,official_id FROM busx_stations"):
        if oid is not None and str(oid) not in ("","0","999"):
            physical[str(oid)].add(sid)
    existing=defaultdict(list)
    for sid,p,station,oid in legacy.execute("""SELECT r.segment_id,r.position,r.station_id,s.official_id
        FROM busx_route_stops r LEFT JOIN busx_stations s ON s.id=r.station_id
        ORDER BY r.segment_id,r.position"""):
        existing[sid].append((p,station,str(oid) if oid is not None else ""))
    out=[]; claims=defaultdict(set)
    for row in base["directions"]:
        did=row["direction_id"];lid=row["official_line_id"]
        status=row["status"]
        if status=="unique_candidate":
            claims[row["matches"][0]["segment_id"]].add(did)
            continue
        for m in row["matches"]:
            claims[m["segment_id"]].add(did)
        item={k:row[k] for k in ("direction_id","official_line_id","origin","destination")}
        item["baseline_status"]=status
        seq=list(candidate.execute("""SELECT position,physical_source_id,label FROM stops
            WHERE direction_id=? ORDER BY position""",(did,)))
        ids=[oid for _,oid,_ in seq]
        endpoints=[p for p in parents[lid] if (norm(p[1]),norm(p[2]))==(norm(row["origin"]),norm(row["destination"]))]
        item["endpoint_segment_ids"]=[p[0] for p in endpoints]
        item["candidate_stops"]=len(seq)
        if status=="invalid_candidate_sequence":
            item["status"]="invalid_sequence"
        elif not parents[lid]:
            item["status"]="missing_parent_review"
        elif not endpoints:
            item["status"]="endpoint_mismatch_review"
        elif len(endpoints)!=1:
            item["status"]="multiple_endpoint_segments"
            for sid,_,_ in endpoints:claims[sid].add(did)
        else:
            sid=endpoints[0][0];claims[sid].add(did)
            item["segment_id"]=sid
            old=existing[sid]
            if old:
                oldids=[oid for _,_,oid in old]
                item["legacy_stops"]=len(old)
                item["same_physical_ids_in_order"]=oldids==ids
                item["candidate_only_ids"]=sorted(set(ids)-set(oldids))
                item["legacy_only_ids"]=sorted(set(oldids)-set(ids))
                item["status"]="existing_sequence_review"
            else:
                missing=sorted({oid for oid in ids if not physical[oid]})
                ambiguous=sorted({oid for oid in ids if len(physical[oid])>1})
                item["missing_physical_ids"]=missing
                item["ambiguous_physical_ids"]=ambiguous
                if missing or ambiguous:item["status"]="station_identity_review"
                else:
                    item["status"]="empty_sequence_candidate"
                    item["proposed_stops"]=[{"position":p,"station_id":next(iter(physical[oid])),
                                              "official_station_id":oid,"label":label} for p,oid,label in seq]
        out.append(item)
    for item in out:
        if item["status"]=="empty_sequence_candidate" and len(claims[item["segment_id"]])!=1:
            item["status"]="competing_segment_review"
            item.pop("proposed_stops",None)
    return {"status":"supplement_review_only","publication":"disabled",
            "line_snapshot":base["line_snapshot"],"relation_snapshot":base["relation_snapshot"],
            "baseline_counts":base["counts"],"counts":dict(Counter(x["status"] for x in out)),
            "proposed_stop_occurrences":sum(len(x.get("proposed_stops",[])) for x in out),
            "directions":out}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("candidate","legacy","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    cpath=a.candidate.resolve(strict=True);lpath=a.legacy.resolve(strict=True)
    if cpath==lpath or a.output.exists() or a.output.resolve() in (cpath,lpath):
        p.error("separate inputs and new output required")
    with closing(sqlite3.connect(cpath.as_uri()+"?mode=ro",uri=True)) as c,closing(sqlite3.connect(lpath.as_uri()+"?mode=ro",uri=True)) as l:
        c.execute("BEGIN");l.execute("BEGIN")
        report=diagnose(c,l)
    atomic_json(a.output,report)
    print(json.dumps({k:v for k,v in report.items() if k!="directions"},ensure_ascii=False))
if __name__=="__main__":main()
