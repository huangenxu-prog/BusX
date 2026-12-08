"""Repair missing dossier paths only when all enumerated raw endpoint intervals
yield the same physical passenger-stop sequence after boundary deduplication.

Boundary deduplication is a candidate interpretation, not a confirmed source
business rule. Never change populated paths, raw records, or production data.
"""
import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro, ident
from busx_route_dossier_v5 import sources
from busx_detail import norm


def boundary(seq):
    # Only consecutive identical physical IDs at the two boundaries.
    seq=tuple(seq)
    while len(seq)>1 and seq[0]==seq[1]:seq=seq[1:]
    while len(seq)>1 and seq[-1]==seq[-2]:seq=seq[:-1]
    return seq


def paths(g,o,d):
    if not o or not d or o==d:return {}, "loop_or_missing_endpoint"
    starts=sorted(p for p,v in g.items() if o in v)
    ends=sorted(p for p,v in g.items() if d in v)
    candidates=defaultdict(list)
    intervals=[(a,b) for a in starts for b in ends if a<b]
    if not intervals:return {}, "no_forward_interval"
    for a,b in intervals:
        if any(not g.get(p) for p in range(a,b+1)):
            return {}, "some_intervals_have_missing_positions"
        middle=[sorted(g[p]) for p in range(a+1,b)]
        count=1
        for v in middle:
            count*=len(v)
            if count>128:return {}, "too_many_internal_variants"
        from itertools import product
        for ss in product(*middle):
            original=(o,*ss,d)
            seq=boundary(original)
            if len(seq)<2:return {}, "invalid_path"
            candidates[seq].append({"start":a,"end":b,"original":list(original)})
            if len(candidates)>1:return dict(candidates), "different_passenger_paths"
    return dict(candidates), "one_passenger_path"


def tests():
    assert list(paths({1:{"a"},2:{"b"},3:{"c"},4:{"c"}},"a","c")[0])==[("a","b","c")]
    assert paths({1:{"a"},2:{"b"},3:{"c"},4:{"x"},5:{"c"}},"a","c")[1]=="different_passenger_paths"
    assert paths({1:{"a"},3:{"c"}},"a","c")[1]=="some_intervals_have_missing_positions"
    assert paths({1:{"a"},2:{"a"},3:{"b"},4:{"c"}},"a","c")[1]=="one_passenger_path"
    assert paths({1:{"a"},2:{"b","x"},3:{"c"}},"a","c")[1]=="different_passenger_paths"
    assert boundary(("a","b","b","c"))==("a","b","b","c")


def run(db,c):
    raw,parents,groups,labels,coords,master,mastercoords,details,revisions=sources(c)
    endpoint_raw=defaultdict(list)
    for oid,payload in c.execute("SELECT segment_id,payload FROM official_relations"):
        r=json.loads(payload)
        lid,seg,st=map(ident,(r.get("line_id"),r.get("segmentid"),r.get("station_id")))
        if seg!=ident(oid) or not lid or not seg:continue
        if lid=="100006":
            endpoint_raw[lid,seg,st].append({k:r.get(k) for k in ("station_number","station_dual_order","station_type","line_type","station_name","id")})
    stats=Counter();remaining=[];samples=[]
    for did,lid,seg,o,d,name,origin,destination,status,raw_evidence in db.execute("""
        SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status,evidence
        FROM dossiers WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id)
        ORDER BY id
    """).fetchall():
        key=(lid,seg)
        issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        info=json.loads(raw_evidence)
        candidates,reason=paths(groups[key],o,d)
        if lid=="100006":
            samples.append({"dossier":did,"name":name,"segment":seg,
                "origin_raw":endpoint_raw[lid,seg,o],"destination_raw":endpoint_raw[lid,seg,d],
                "result":reason})
        if len(candidates)!=1 or reason!="one_passenger_path" or "catalogue_retired" in issues:
            stats[reason]+=1;remaining.append({"id":did,"line":name,"segment":seg,"from":origin,"to":destination,"reason":reason});continue
        seq,variants=next(iter(candidates.items()))
        prior={boundary(v) for v in info.get("path_sources",{}).values() if v}
        prior.update(boundary(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
        if prior and prior!={seq}:
            stats["prior_path_disagrees"]+=1;remaining.append({"id":did,"line":name,"segment":seg,"from":origin,"to":destination,"reason":"prior_path_disagrees"});continue
        def station(s):
            local=labels[key][s];global_=master[s]
            if len(local)==1 and (not global_ or norm(next(iter(local))) in {norm(n) for n in global_}):return next(iter(local))
            if len(global_)==1:return next(iter(global_))
            return None
        stops=[(i,s,station(s),json.dumps(sorted(coords[key][s] or mastercoords[s]))) for i,s in enumerate(seq,1)]
        db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*r) for r in stops))
        issues.discard("path_missing");issues.discard("path_conflict")
        issues.add("endpoint_interval_candidate_review")
        if any(tuple(v["original"])!=seq for v in variants):
            issues.add("boundary_duplicate_semantics_review");stats["boundary_equivalent_paths_added"]+=1
        else:stats["continuous_paths_added"]+=1
        if not all(r[2] for r in stops):issues.add("station_name_missing")
        if any(len(json.loads(r[3]))!=1 for r in stops):issues.add("station_coordinate_review")
        status="filled_needs_review" if name and origin and destination and all(r[2] for r in stops) and "invalid_or_missing_departures" not in issues else "incomplete"
        info.update(status=status,issues=sorted(issues),terminal_interval_evidence={"raw_variants":variants,"passenger_candidate":list(seq)})
        db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
        db.executemany("INSERT INTO pending VALUES(?,?)",((did,r) for r in sorted(issues)))
        stats["paths_added"]+=1
    return stats,remaining,samples


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();tests()
    if len({x.resolve() for x in (a.legacy,a.input,a.output)})!=3 or a.output.exists():p.error("new output required")
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as c,closing(ro(a.input)) as src,closing(sqlite3.connect(a.output)) as db:
            c.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished dossier required")
            src.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats,remaining,samples=run(db,c)
                if db.execute("SELECT count(*) FROM plans").fetchone()[0]!=before:raise ValueError("plans changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','8')")
            print(json.dumps({"changes":dict(stats),"status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
               "paths_filled":db.execute("SELECT count(DISTINCT dossier_id) FROM stops").fetchone()[0],
               "remaining_paths":len(remaining),"remaining_reasons":dict(Counter(r["reason"] for r in remaining)),"plans":before},ensure_ascii=False,indent=2))
            print("TERMINAL_RAW_EVIDENCE")
            for r in samples:print(json.dumps(r,ensure_ascii=False))
            print("ROUTE_DOSSIER_V8_OK",a.output)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":main()
