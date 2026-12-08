"""Read-only raw event corroboration of unresolved official operating dossiers.

Area-field presence and ID families are evidence partitions, not revision dates.
Observed sequences remain candidates because vehicle IDs can be masked.
Never publish paths, change raw inputs, or overwrite a populated dossier.
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro, ident
from busx_route_dossier_v5 import sources
from busx_dossier_versions import read_rows
from busx_dossier_cohort_verify import options
from busx_detail import norm
sys.path.insert(0,str(Path(__file__).resolve().parent/"core"))
from event_conflicts import filter_for_analysis
from journeys import observed_candidates


def area_partitions(records):
    groups=defaultdict(list)
    for rid,rows in records.items():
        for p,s,q,sig in rows:
            raw=json.loads(sig)
            a=raw.get("area_no")
            for key in ("all", "area_present" if a is not None and str(a).strip() else "area_empty",
                        "area_value:"+str(a), "id_length:"+str(len(rid))):
                groups[key].append((p,s,q,rid))
    return groups


def possible(records,o,d):
    """Recover physical and dual-ID sequence together, with source provenance."""
    if not o or not d:return {}
    out=defaultdict(set)
    for label,rows in area_partitions(records).items():
        g=defaultdict(set)
        for p,s,q,rid in rows:
            g[p].add((s,q))
        starts=sorted(p for p,v in g.items() if any(s==o for s,q in v))
        ends=sorted(p for p,v in g.items() if any(s==d for s,q in v))
        for a in starts:
            for b in ends:
                if a>=b:continue
                seq=[]
                for p in range(a,b+1):
                    ss=g.get(p,set())
                    if p==a:ss={x for x in ss if x[0]==o}
                    if p==b:ss={x for x in ss if x[0]==d}
                    if len(ss)!=1:break
                    s,q=next(iter(ss))
                    if not q:break
                    seq.append((s,q))
                if len(seq)==b-a+1 and len({q for s,q in seq})==len(seq):
                    out[tuple(seq)].add(label)
    return out


def matching(events,seq,start,end):
    if len(seq)<2 or len(set(seq))!=len(seq):return []
    result=[]
    for j in observed_candidates(events,seq):
        if start<=j["date"]<end:
            result.append(j)
    return result


def claim(j):
    return (j["date"],j["direction"],j["vehicle"],tuple(j["evidence"][0]))


def run(db,legacy,events,start,end):
    rawgroups,rawstats=read_rows(legacy)
    raw_names,parents,groups,labels,coords,master,mastercoords,details,revisions=sources(legacy)
    rows=db.execute("""
       SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,
              destination_name,status,evidence
       FROM dossiers WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id)
       ORDER BY line_id,id
    """).fetchall()
    # Also compare starts against already known paths on the same parent line.
    # This reduces short-turn and alternative-path claims, but masked vehicle
    # identity remains unverified. Do not interpret counts as distinct buses.
    known=defaultdict(list)
    for did,lid,seg,o,d in db.execute("SELECT id,line_id,segment_id,origin_code,destination_code FROM dossiers"):
        seq=tuple(s for s, in db.execute("SELECT station_id FROM stops WHERE dossier_id=? ORDER BY position",(did,)))
        if seq:known[lid].append((did,seg,seq))
    prepared=defaultdict(list)
    stats=Counter()
    for row in rows:
        did,lid,seg,o,d,name,origin,destination,status,ev=row
        key=lid,seg
        opts=possible(rawgroups[key],o,d)
        prepared[lid].append((row,opts))
        stats["dossiers_with_ordered_raw_candidates"]+=bool(opts)
        stats["area_partition_candidates"]+=sum(any(s.startswith("area_") for s in v) for v in opts.values())
    db.execute("""CREATE TABLE dossier_raw_event_evidence(
        dossier_id INTEGER PRIMARY KEY REFERENCES dossiers(id),payload TEXT NOT NULL)""")
    pending=[]
    for lid,items in prepared.items():
        records=events.execute("""
          SELECT vehicle,direction,station,event_type,event_time FROM events
          WHERE line_id=? AND event_time>=? AND event_time<? ORDER BY event_time
        """,(lid,start,end)).fetchall()
        stats["source_event_rows"]+=len(records)
        matches={}
        claims=defaultdict(set)
        for row,opts in items:
            did=row[0]
            for seq in opts:
                dual=tuple(q for _,q in seq)
                js=matching(records,dual,start,end)
                matches[did,seq]=js
                for j in js:claims[claim(j)].add((did,seq))
        for did,seg,physical in known[lid]:
            if not physical:continue
            bystation=defaultdict(set)
            for rid,rr in rawgroups[lid,seg].items():
                for p,s,q,sig in rr:
                    if q:bystation[s].add(q)
            if not all(len(bystation[s])==1 for s in physical):continue
            dual=tuple(next(iter(bystation[s])) for s in physical)
            for j in matching(records,dual,start,end):
                claims[claim(j)].add((did,tuple(zip(physical,dual))))
        for row,opts in items:
            did,lid,seg,o,d,name,origin,destination,status,ev=row
            key=lid,seg
            info=json.loads(ev)
            issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
            evidence=[]
            supported=[]
            for seq,parts in sorted(opts.items()):
                js=matches[did,seq]
                unique={claim(j):j for j in js if len(claims[claim(j)])==1}
                days=sorted({j["date"] for j in unique.values()})
                dirs=sorted({j["direction"] for j in unique.values()})
                e={"stations":[s for s,q in seq],"event_station_ids":[q for s,q in seq],
                   "partitions":sorted(parts),"complete_sequence_candidates":len(js),
                   "unshared_sequence_candidates":len(unique),"dates":days,"directions":dirs}
                evidence.append(e)
                if len(days)>=2 and len(dirs)==1:supported.append((seq,e))
            db.execute("INSERT INTO dossier_raw_event_evidence VALUES(?,?)",(did,json.dumps(evidence,ensure_ascii=False)))
            prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
            prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
            if not opts:reason="no_complete_ordered_partition"
            elif not supported:reason="no_two_day_unshared_sequence_evidence"
            elif len(supported)!=1:reason="multiple_observed_candidates"
            elif "catalogue_retired" in issues:reason="retired_review"
            else:
                seq,e=supported[0]
                physical=tuple(s for s,q in seq)
                reason="prior_path_disagrees" if prior and prior!={physical} else None
            if reason:
                stats[reason]+=1
                pending.append({"id":did,"line_id":lid,"name":name,"segment":seg,
                    "from":origin,"to":destination,"reason":reason,"candidates":evidence})
                continue
            def station(s):
                a=labels[key][s];b=master[s]
                if len(a)==1 and (not b or norm(next(iter(a))) in {norm(x) for x in b}):return next(iter(a))
                if len(b)==1:return next(iter(b))
                return None
            stops=[(i,s,station(s),json.dumps(sorted(coords[key][s] or mastercoords[s])))
                   for i,(s,q) in enumerate(seq,1)]
            db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*s) for s in stops))
            issues.discard("path_missing");issues.discard("path_conflict")
            issues.add("raw_observed_sequence_candidate_review")
            if any(not s[2] for s in stops):issues.add("station_name_missing")
            if any(len(json.loads(s[3]))!=1 for s in stops):issues.add("station_coordinate_review")
            status="filled_needs_review" if name and origin and destination and all(s[2] for s in stops) and "invalid_or_missing_departures" not in issues else "incomplete"
            info.update(status=status,issues=sorted(issues),raw_event_path_candidate=e)
            db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
            db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
            db.executemany("INSERT INTO pending VALUES(?,?)",((did,x) for x in sorted(issues)))
            stats["paths_added"]+=1
    return stats,pending


def tests():
    def r(p,s,q,area):return (p,s,q,json.dumps({"area_no":area}))
    records={"1":{r(1,"a","1","x")},"2":{r(2,"b","2","x")},
             "3":{r(3,"c","4","x")},"14":{r(1,"a","1",None)},
             "15":{r(2,"b","2",None)},"16":{r(3,"x","3",None)},
             "17":{r(4,"c","4",None)}}
    got=possible(records,"a","c")
    assert "area_present" in got[(("a","1"),("b","2"),("c","4"))]
    assert "area_empty" in got[(("a","1"),("b","2"),("x","3"),("c","4"))]
    assert not possible(records,"c","a")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","events","output","worklist"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--start",default="2026-12-04")
    p.add_argument("--end",default="2026-12-08",help="exclusive local date")
    a=p.parse_args();tests()
    if not 1<=(dt.date.fromisoformat(a.end)-dt.date.fromisoformat(a.start)).days<=7:p.error("invalid date window")
    if len({x.resolve() for x in (a.legacy,a.input,a.events,a.output,a.worklist)})!=5 or a.output.exists() or a.worklist.exists():p.error("distinct inputs and new outputs required")
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as legacy,closing(ro(a.input)) as src,closing(ro(a.events)) as events,closing(sqlite3.connect(a.output)) as db:
            legacy.execute("BEGIN");events.execute("BEGIN")
            filter_for_analysis(events)
            bounds=events.execute("SELECT min(event_time),max(event_time),count(*) FROM events WHERE event_time>=? AND event_time<?",(a.start,a.end)).fetchone()
            if not bounds[2]:raise ValueError("no events in requested window")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished input required")
            src.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats,pending=run(db,legacy,events,a.start,a.end)
                if db.execute("SELECT count(*) FROM plans").fetchone()[0]!=before:raise ValueError("plans changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','11')")
            summary={"event_window":[a.start,a.end],"source_event_bounds":bounds,
                "changes":dict(stats),"status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
                "paths_filled":db.execute("SELECT count(DISTINCT dossier_id) FROM stops").fetchone()[0],
                "remaining_paths":len(pending),"plans":before}
        with a.worklist.open("x",encoding="utf8") as f:json.dump(pending,f,ensure_ascii=False,indent=2)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        for row in pending:
            if row["line_id"]=="100006":
                print(json.dumps({**row,"candidates":[{k:v for k,v in x.items() if k not in ("stations","event_station_ids")}|{"stops":len(x["stations"])} for x in row["candidates"]]},ensure_ascii=False))
        print("ROUTE_DOSSIER_V11_OK",a.output,a.worklist)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":
    main()
