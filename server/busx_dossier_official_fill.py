"""Incremental archive-only dossier completion, with explicit evidence tiers.

Unique complete official path candidates can be stored for review without
requiring complete vehicle journeys. Do not promote current validity, erase
competing evidence, modify previously populated paths or publish to the app.
"""
import argparse
import datetime as dt
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro
from busx_route_dossier_v5 import sources
from busx_dossier_event_verify import read_rows, possible, filter_for_analysis
from busx_detail import norm


def previous_paths(db, did, info):
    out=set()
    for key in ("path_sources","supplementary_path_candidates"):
        out.update(tuple(v) for v in info.get(key,{}).values() if v)
    for raw, in db.execute("SELECT payload FROM route_version_candidates WHERE dossier_id=?",(did,)):
        v=json.loads(raw).get("stations")
        if v:out.add(tuple(v))
    for raw, in db.execute("SELECT payload FROM cohort_verification WHERE dossier_id=?",(did,)):
        for row in json.loads(raw):
            if row.get("stations"):out.add(tuple(row["stations"]))
    for raw, in db.execute("SELECT payload FROM dossier_raw_event_evidence WHERE dossier_id=?",(did,)):
        for row in json.loads(raw):
            if row.get("stations"):out.add(tuple(row["stations"]))
    return out


def select(opts, previous):
    paths={tuple(s for s,q in seq) for seq in opts}
    if not paths:return None,"no_complete_official_path"
    if len(paths)>1:return None,"multiple_official_paths"
    path=next(iter(paths))
    if previous and previous!={path}:return None,"conflicting_prior_evidence"
    return path,None


def coverage(seq, counts):
    result={}
    for direction,days in counts.items():
        if direction not in ("1","2","3"):continue
        byday={}
        for day,stations in days.items():
            n=sum(stations[q]>0 for s,q in seq)
            byday[day]={"observed_positions":n,"total_positions":len(seq),
                "origin_events":stations[seq[0][1]],"destination_events":stations[seq[-1][1]],
                "unobserved_positions":[i for i,(s,q) in enumerate(seq,1) if not stations[q]]}
        result[direction]=byday
    return result


def run(db,legacy,events,start,end):
    records,_=read_rows(legacy)
    names,parents,groups,labels,coords,master,mastercoords,details,revisions=sources(legacy)
    stats=Counter();work=[];examples=[]
    db.execute("""CREATE TABLE official_path_review(
        dossier_id INTEGER PRIMARY KEY REFERENCES dossiers(id),
        payload TEXT NOT NULL)""")
    targets=defaultdict(list)
    for row in db.execute("""SELECT id,line_id,segment_id,origin_code,destination_code,line_name,
        origin_name,destination_name,status,evidence FROM dossiers
        WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id)
        ORDER BY id"""):
        targets[row[1]].append(row)
    for lid,rows in targets.items():
        counts=defaultdict(lambda:defaultdict(Counter))
        for direction,day,station,n in events.execute("""SELECT direction,substr(event_time,1,10),station,count(*)
            FROM events WHERE line_id=? AND event_time>=? AND event_time<?
            GROUP BY direction,substr(event_time,1,10),station""",(lid,start,end)):
            counts[direction][day][station]=n
        event_count=sum(sum(s.values()) for ds in counts.values() for s in ds.values())
        for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
            key=lid,seg
            info=json.loads(raw)
            issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
            opts=possible(records[key],o,d)
            previous=previous_paths(db,did,info)
            path,why=select(opts,previous)
            def station(s):
                a=labels[key][s];b=master[s]
                if a and len({norm(x) for x in a})==1 and (not b or {norm(x) for x in a}&{norm(x) for x in b}):
                    return sorted(a)[0]
                if len(b)==1:return next(iter(b))
                return None
            exact_names=sorted(names[key])
            evidence={"official_name_candidates":exact_names,"parent_event_count":event_count,
                "event_window":[start,end],
                "paths":[{"stations":[s for s,q in seq],"event_station_ids":[q for s,q in seq],
                          "partitions":sorted(parts),"station_event_coverage":coverage(seq,counts)}
                         for seq,parts in sorted(opts.items())],
                "previous_paths":[list(v) for v in sorted(previous)],
                "event_coverage_semantics":"parent line and station events only; not trip or direction verification"}
            if not why and "catalogue_retired" in issues:why="retired_review"
            if not why and (len(exact_names)!=1 or norm(exact_names[0])!=norm(name)):
                why="official_operating_name_unresolved"
            if not why and (not origin or not destination):
                why="endpoint_name_unresolved"
            if not why and (not path or not all(station(s) for s in path)):
                why="station_names_unresolved"
            if not why and (norm(station(path[0]))!=norm(origin) or norm(station(path[-1]))!=norm(destination)):
                why="endpoint_name_conflict"
            if why:
                stats[why]+=1
                positions=groups[key]
                work.append({"id":did,"line_id":lid,"segment_id":seg,"name":name,"origin_code":o,
                    "destination_code":d,"from":origin,"to":destination,"reason":why,
                    "official_relation_positions":len(positions),
                    "origin_positions":sorted(p for p,v in positions.items() if o in v),
                    "destination_positions":sorted(p for p,v in positions.items() if d in v),
                    "official_candidate_paths":len(evidence["paths"]),
                    "parent_event_count":event_count,
                    "planned_departures":db.execute("SELECT count(*) FROM plans WHERE dossier_id=?",(did,)).fetchone()[0],
                    "evidence":evidence})
                evidence["decision"]=why
            else:
                stops=[(i,s,station(s),json.dumps(sorted(coords[key][s] or mastercoords[s])))
                       for i,s in enumerate(path,1)]
                db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*r) for r in stops))
                issues.discard("path_missing")
                # Preserve any other review condition. This is not route verification.
                issues.add("official_order_candidate_unverified")
                if any(len(json.loads(r[3]))!=1 for r in stops):issues.add("station_coordinate_review")
                status="incomplete" if "invalid_or_missing_departures" in issues else "filled_needs_review"
                evidence["decision"]="official_candidate_stored"
                info.update(status=status,issues=sorted(issues),official_path_review=evidence)
                db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
                db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
                db.executemany("INSERT INTO pending VALUES(?,?)",((did,x) for x in sorted(issues)))
                stats["official_candidates_added"]+=1
            db.execute("INSERT INTO official_path_review VALUES(?,?)",(did,json.dumps(evidence,ensure_ascii=False)))
            if lid=="100006":
                examples.append({"id":did,"name":name,"segment":seg,"decision":evidence["decision"],
                                 "parent_event_count":event_count,
                                 "paths":[{"stops":len(x["stations"]),"coverage":x["station_event_coverage"]} for x in evidence["paths"]]})
    return stats,work,examples


def self_test():
    a=(("x","1"),("y","2"));b=(("x","1"),("z","3"),("y","2"))
    assert select({a:{"area_empty"}},set())==(("x","y"),None)
    assert select({a:{"area_empty"},b:{"area_present"}},set())[0] is None
    assert select({a:{"area_empty"}},{("x","z","y")})[0] is None
    assert select({},set())[0] is None
    assert coverage(a,{"1":{"2026-12-05":Counter({"1":2})}})["1"]["2026-12-05"]["unobserved_positions"]==[2]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","events","output","worklist"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--start",default="2026-12-04")
    p.add_argument("--end",default="2026-12-08")
    a=p.parse_args();self_test()
    if not 1<=(dt.date.fromisoformat(a.end)-dt.date.fromisoformat(a.start)).days<=7:p.error("invalid window")
    if len({v.resolve() for v in (a.legacy,a.input,a.events,a.output,a.worklist)})!=5 or a.output.exists() or a.worklist.exists():p.error("distinct inputs and new outputs required")
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as legacy,closing(ro(a.input)) as src,closing(ro(a.events)) as events,closing(sqlite3.connect(a.output)) as db:
            legacy.execute("BEGIN");events.execute("BEGIN");filter_for_analysis(events)
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished input required")
            src.backup(db);db.execute("PRAGMA foreign_keys=ON")
            plans=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            old_stops=dict(db.execute("SELECT dossier_id,count(*) FROM stops GROUP BY dossier_id"))
            with db:
                stats,work,examples=run(db,legacy,events,a.start,a.end)
                if db.execute("SELECT count(*) FROM plans").fetchone()[0]!=plans:raise ValueError("plans changed")
                now=dict(db.execute("SELECT dossier_id,count(*) FROM stops GROUP BY dossier_id"))
                if any(now.get(k)!=v for k,v in old_stops.items()):raise ValueError("populated path changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','12')")
            summary={"changes":dict(stats),"status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
                     "paths_filled":len(now),"new_official_candidates_not_verified":stats["official_candidates_added"],
                     "remaining_paths":len(work),"remaining_parent_ids":len({r["line_id"] for r in work}),"plans":plans}
        with a.worklist.open("x",encoding="utf8") as f:json.dump(work,f,ensure_ascii=False,indent=2)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        for e in examples:print(json.dumps(e,ensure_ascii=False))
        print("ROUTE_DOSSIER_V12_OK",a.output,a.worklist)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":
    main()
