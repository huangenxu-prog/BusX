"""Resolve archive dossier names using exact official pairs, and triage missing paths.
No production writes. Original display names remain in evidence; no present-day
verification is implied. Do not invent routes from endpoint names.
"""
import argparse
import json
import sqlite3
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro
from busx_route_dossier_v5 import sources,route_label
from busx_detail import norm


def name_for(values):
    return next(iter(values)) if len(values)==1 else None


def classify(g,o,d):
    if not g:return "no_exact_relation_rows"
    if not o or not d:return "missing_plan_endpoint_code"
    a=sorted(p for p,v in g.items() if o in v)
    b=sorted(p for p,v in g.items() if d in v)
    if not a or not b:return "endpoint_absent_from_exact_relation"
    intervals=[(x,y) for x in a for y in b if x<y]
    if not intervals:return "no_forward_endpoint_interval"
    if len(intervals)>1:return "multiple_endpoint_intervals"
    x,y=intervals[0]
    gaps=[p for p in range(x,y+1) if not g.get(p)]
    conflicts=[p for p in range(x,y+1) if len(g.get(p,{}))>1]
    if gaps:return "missing_internal_positions"
    if conflicts:return "multiple_stations_at_position"
    return "continuous_raw_interval_needs_review"


def resolve(db,source):
    raw,parents,groups,labels,coords,master,mastercoords,details,revisions=sources(source)
    stats=Counter();todo=[];changed=[]
    for did,lid,seg,o,d,name,origin,destination,status,ev in db.execute("""
       SELECT id,line_id,segment_id,origin_code,destination_code,line_name,
              origin_name,destination_name,status,evidence FROM dossiers ORDER BY id
    """).fetchall():
        key=lid,seg;g=groups[key]
        issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        info=json.loads(ev)
        exact=name_for(raw[key])
        if exact and g and norm(name)!=norm(exact):
            previous=name
            name=exact
            info["resolved_official_archive_name"]={"previous":previous,"name":exact,
                "source":"official_lines exact line_id + segment_id, with exact relation rows",
                "current_name_verified":False}
            issues.discard("line_name_missing")
            issues.discard("line_name_conflict")
            issues.discard("exact_operating_name_review")
            issues.discard("line_name_candidate_review")
            issues.add("official_archive_name_revision_review")
            stats["names_corrected" if previous else "names_added"]+=1
            changed.append({"line_id":lid,"segment":seg,"old":previous,"new":name,"from":origin,"to":destination})
        n,missing=db.execute("SELECT count(*),coalesce(sum(name IS NULL OR name=''),0) FROM stops WHERE dossier_id=?",(did,)).fetchone()
        if not n:
            why=classify(g,o,d)
            a=[p for p,v in g.items() if o in v];b=[p for p,v in g.items() if d in v]
            relevant_names=raw[key] or ({name} if name else set())
            cache_count=sum(len(details[route_label(x)]) for x in relevant_names)
            todo.append({"dossier":did,"line_id":lid,"segment":seg,"name":name,"from":origin,"to":destination,
              "origin_code":o,"destination_code":d,"reason":why,"relation_positions":len(g),
              "origin_positions":sorted(a),"destination_positions":sorted(b),
              "cached_details":cache_count,"raw_names":sorted(raw[key]),
              "daily_plans":db.execute("SELECT count(*) FROM plans WHERE dossier_id=?",(did,)).fetchone()[0]})
        complete=bool(name and origin and destination and n and not missing and "invalid_or_missing_departures" not in issues)
        status=("filled_needs_review" if issues else "archive_filled") if complete else "incomplete"
        info.update(line_name=name,status=status,issues=sorted(issues))
        db.execute("UPDATE dossiers SET line_name=?,status=?,evidence=? WHERE id=?",(name,status,json.dumps(info,ensure_ascii=False),did))
        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
        db.executemany("INSERT INTO pending VALUES(?,?)",((did,r) for r in issues))
    return stats,todo,changed


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","output","worklist"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if len({x.resolve() for x in (a.legacy,a.input,a.output,a.worklist)})!=4 or a.output.exists() or a.worklist.exists():p.error("distinct new outputs required")
    assert classify({1:{"a":set()},3:{"b":set()}},"a","b")=="missing_internal_positions"
    assert classify({1:{"a":set()},2:{"b":set()}},"a","b")=="continuous_raw_interval_needs_review"
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as source,closing(ro(a.input)) as old,closing(sqlite3.connect(a.output)) as db:
            source.execute("BEGIN")
            if old.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished input required")
            old.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats,todo,changed=resolve(db,source)
                if db.execute("SELECT count(*) FROM plans").fetchone()[0]!=before:raise ValueError("plan count changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','7')")
            print(json.dumps({"changes":dict(stats),"status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
                "missing_paths":len(todo),"missing_path_reasons":dict(Counter(r["reason"] for r in todo)),
                "missing_path_details_cached":sum(bool(r["cached_details"]) for r in todo),
                "names_missing":db.execute("SELECT count(*) FROM dossiers WHERE line_name IS NULL").fetchone()[0],
                "plans":before},ensure_ascii=False,indent=2))
        with a.worklist.open("x",encoding="utf8") as f:json.dump({"missing_paths":todo,"name_changes":changed},f,ensure_ascii=False,indent=2)
        print("PRIORITY_PATH_EVIDENCE")
        for r in todo:
            if r["line_id"] in ("3","100006","200328","500608"):
                print(json.dumps(r,ensure_ascii=False))
        print("ROUTE_DOSSIER_RESOLVE_OK",a.output,a.worklist)
    except BaseException:
        a.output.unlink(missing_ok=True);raise

if __name__=="__main__":main()
