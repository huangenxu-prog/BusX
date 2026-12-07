"""Read-only segment identity bridge, tied to an immutable source snapshot."""
import argparse
import datetime as dt
import json
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from app_mapping import review
from business_query import metadata
from reconcile import norm
from yesterday_reference import reference
from analyze import atomic_json

def bridge(candidate,legacy,stage):
    meta=metadata(candidate)
    for kind,key in (("lines","line_snapshot"),("relations","relation_snapshot")):
        row=stage.execute("SELECT digest FROM active_snapshots WHERE kind=?",(kind,)).fetchone()
        if not row or row[0]!=meta[key]:raise ValueError("source snapshot mismatch")
    base=review(candidate,legacy)
    groups=defaultdict(lambda:defaultdict(set))
    for lid,seg,p,eid,pid in stage.execute("""SELECT official_id,segment_id,position,event_station_id,physical_source_id
        FROM station_observations WHERE digest=?""",(meta["relation_snapshot"],)):
        try:p=int(p)
        except (TypeError,ValueError):continue
        if seg and p>0:groups[lid,seg][p].add((eid,pid))
    by_line=defaultdict(list)
    for (lid,seg),positions in groups.items():by_line[lid].append((seg,positions))
    retired=set()
    if legacy.execute("SELECT 1 FROM sqlite_master WHERE name='busx_retired_segments'").fetchone():
        retired={r[0] for r in legacy.execute("SELECT id FROM busx_retired_segments")}
    segments=defaultdict(list)
    for sid,oid,lid,o,d in legacy.execute("""SELECT s.id,s.official_id,l.official_id,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id"""):
        segments[str(oid)].append((sid,str(lid),o,d))
    stops=defaultdict(list)
    for sid,p,station,oid in legacy.execute("""SELECT r.segment_id,r.position,r.station_id,s.official_id
        FROM busx_route_stops r LEFT JOIN busx_stations s ON s.id=r.station_id ORDER BY r.segment_id,r.position"""):
        stops[sid].append((p,station,str(oid or "")))
    claims=defaultdict(set);out=[]
    for row in base["directions"]:
        did=row["direction_id"];lid=row["official_line_id"]
        item=dict(row,method="baseline",baseline_status=row["status"])
        for m in row["matches"]:claims[m["segment_id"]].add(did)
        if row["status"]=="unique_candidate":
            out.append(item);continue
        item.update(matches=[],method="segment_identity")
        seq=list(candidate.execute("SELECT position,event_station_id,physical_source_id FROM stops WHERE direction_id=? ORDER BY position",(did,)))
        if len(seq)<2 or [p for p,_,_ in seq]!=list(range(1,len(seq)+1)) or any(not e or not p or p in ("0","999") for _,e,p in seq):
            item["status"]="invalid_sequence";out.append(item);continue
        ids=[(seg,any(len(v)>1 for v in positions.values())) for seg,positions in by_line[lid]
             if set(positions)=={p for p,_,_ in seq} and all((e,pid) in positions[p] for p,e,pid in seq)]
        item["source_segments"]=[seg for seg,_ in ids]
        for seg,_ in ids:
            for sid,_,_,_ in segments[seg]:claims[sid].add(did)
        if len(ids)!=1:item["status"]="source_segment_ambiguous"
        elif len(segments[ids[0][0]])!=1:item["status"]="missing_or_duplicate_segment"
        else:
            oid,variants=ids[0];sid,parent,o,d=segments[oid][0]
            item.update(official_segment_id=oid,legacy_line_id=parent,source_variants=variants)
            old=stops[sid];endpoints=(norm(o),norm(d));expected=(norm(row["origin"]),norm(row["destination"]))
            if sid in retired:item["status"]="retired"
            elif endpoints!=expected:item["status"]="reversed_endpoints" if endpoints==expected[::-1] else "endpoint_mismatch"
            elif [(p,pid) for p,_,pid in old]!=[(p,pid) for p,_,pid in seq]:item["status"]="empty_sequence" if not old else "sequence_mismatch"
            else:
                item["status"]="unique_candidate"
                item["matches"]=[{"segment_id":sid,"positions":[{"position":p,"station_id":s,"official_station_id":pid} for p,s,pid in old]}]
        out.append(item)
    for row in out:
        if row["status"]=="unique_candidate" and len(claims[row["matches"][0]["segment_id"]])!=1:
            row["status"]="competing_direction"
    valid=[r for r in out if r["status"]=="unique_candidate"]
    return {"status":"mapping_review_only","publication":"disabled","coverage":"unverified",
            "line_snapshot":meta["line_snapshot"],"relation_snapshot":meta["relation_snapshot"],
            "counts":dict(Counter(r["status"] for r in out)),
            "methods":dict(Counter(r["method"] for r in valid)),
            "matched_stop_occurrences":sum(len(r["matches"][0]["positions"]) for r in valid),
            "directions":out}

def audit(candidate,mapping,day):
    valid=[r for r in mapping["directions"] if r["status"]=="unique_candidate"]
    directions=stops=samples=0
    for r in valid:
        has=False
        for s in r["matches"][0]["positions"]:
            n=len(reference(candidate,r["direction_id"],s["position"],day)["samples"])
            stops+=bool(n);samples+=n;has=has or bool(n)
        directions+=has
    return {"date":day,"source_date":(dt.date.fromisoformat(day)-dt.timedelta(days=1)).isoformat(),
            "mapped_directions":len(valid),"directions_with_samples":directions,
            "mapped_stop_occurrences":mapping["matched_stop_occurrences"],"stops_with_samples":stops,
            "sample_count":samples,"coverage":"unverified","publication":"disabled"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("candidate","legacy","stage","output"):p.add_argument("--"+key,type=Path,required=True)
    p.add_argument("--date",action="append",default=[])
    a=p.parse_args()
    inputs=[x.resolve(strict=True) for x in (a.candidate,a.legacy,a.stage)]
    if len(set(inputs))!=3 or a.output.exists() or a.output.resolve() in inputs:p.error("separate inputs and new output required")
    with closing(sqlite3.connect(inputs[0].as_uri()+"?mode=ro",uri=True)) as c,closing(sqlite3.connect(inputs[1].as_uri()+"?mode=ro",uri=True)) as l,closing(sqlite3.connect(inputs[2].as_uri()+"?mode=ro",uri=True)) as s:
        for db in (c,l,s):db.execute("BEGIN")
        result=bridge(c,l,s)
        result["reference_audits"]=[audit(c,result,day) for day in a.date]
    atomic_json(a.output,result)
    print(json.dumps({k:v for k,v in result.items() if k!="directions"},ensure_ascii=False))
if __name__=="__main__":main()
