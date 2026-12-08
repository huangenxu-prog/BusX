"""Incremental route dossier repair with explicit source evidence. No live writes."""
import argparse
import json
import sqlite3
from collections import defaultdict, Counter
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro, ident
from busx_route_dossier_v2 import interval
from busx_route_dossier_v5 import sources
from busx_detail import norm


def exact_name(values):
    return next(iter(values)) if len(values)==1 else None


def aligned(seq, groups):
    """A sibling candidate must fit one fixed forward order offset, with
    at least one interior observed station. Missing positions are not proof."""
    if len(seq)<3 or not groups:return None
    observed={p:set(ss) for p,ss in groups.items() if ss}
    shifts=[]
    for start in range(min(observed)-len(seq)+1,max(observed)+1):
        supported=[i for i,s in enumerate(seq) if s in observed.get(start+i,set())]
        if 0 not in supported or len(seq)-1 not in supported or len(supported)<3:continue
        if any(start+i in observed and s not in observed[start+i] for i,s in enumerate(seq)):continue
        shifts.append((start,len(supported)))
    return shifts[0] if len(shifts)==1 else None


def run(db, legacy):
    raw_names,parents,groups,labels,coords,global_labels,global_coords,details,revisions=sources(legacy)
    raw_labels=defaultdict(set)
    for stations in labels.values():
        for sid,names in stations.items():raw_labels[sid].update(names)
    rows=db.execute("""SELECT id,line_id,segment_id,origin_code,destination_code,
        line_name,origin_name,destination_name,status,evidence FROM dossiers ORDER BY id""").fetchall()
    existing=defaultdict(list)
    for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
        seq=tuple(r[0] for r in db.execute("SELECT station_id FROM stops WHERE dossier_id=? ORDER BY position",(did,)))
        official=exact_name(raw_names[lid,seg])
        if len(seq)>=2 and seq[0]==o and seq[-1]==d and official and norm(official)==norm(name):
            existing[lid,norm(official)].append((did,seg,seq))
    stats=Counter();queue=[]
    for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
        key=lid,seg
        info=json.loads(raw);issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        evidence={}
        official=exact_name(raw_names[key])
        if not official:
            issues.add("exact_operating_name_review")
        elif name and norm(name)!=norm(official):
            issues.add("exact_operating_name_review")
            evidence["exact_official_name_candidate"]=official
        elif official and not name:
            name=official;issues.discard("line_name_missing");stats["names_added"]+=1
            evidence["name_source"]="exact_official_line_segment"
        def station(s):
            local=labels[key][s];master=global_labels[s];original=raw_labels[s]
            if local and len({norm(n) for n in local})==1 and (not master or {norm(n) for n in local}&{norm(n) for n in master}):
                return sorted(local)[0]
            if len(master)==1:return next(iter(master))
            if not master and len(original)==1:return next(iter(original))
            return None
        if not origin and station(o):origin=station(o);stats["origins_added"]+=1
        if not destination and station(d):destination=station(d);stats["destinations_added"]+=1
        if origin and destination:issues.discard("endpoint_name_missing")
        stops=db.execute("SELECT position,station_id,name,coordinates FROM stops WHERE dossier_id=? ORDER BY position",(did,)).fetchall()
        if not stops and o and d and official and "catalogue_retired" not in issues:
            candidates=defaultdict(list)
            for donor,donor_seg,full in existing[lid,norm(official)]:
                if donor==did:continue
                sub=interval(full,o,d)
                if not sub:continue
                match=aligned(sub,groups[key])
                if match:
                    candidates[sub].append({"donor_dossier":donor,"donor_segment":donor_seg,
                        "position_start":match[0],"supported_positions":match[1],"total_positions":len(sub)})
            evidence["sibling_candidates"]=[{"stations":list(seq),"evidence":ev} for seq,ev in candidates.items()]
            if len(candidates)==1:
                seq=next(iter(candidates))
                prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
                prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
                if prior and prior!={seq}:
                    issues.add("sibling_path_version_review")
                else:
                    stops=[(i,s,station(s),json.dumps(sorted(coords[key][s] or global_coords[s])))
                           for i,s in enumerate(seq,1)]
                    db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*r) for r in stops))
                    issues.discard("path_missing");issues.discard("path_conflict")
                    issues.add("sibling_path_candidate_review");stats["paths_added"]+=1
            elif len(candidates)>1:issues.add("sibling_path_conflict")
        if stops:
            new=[]
            for p,s,n,xy in stops:
                if not n and station(s):n=station(s);stats["stop_names_added"]+=1
                new.append((p,s,n,xy))
                db.execute("UPDATE stops SET name=? WHERE dossier_id=? AND position=?",(n,did,p))
            stops=new
            if all(r[2] for r in stops):issues.discard("station_name_missing")
            else:issues.add("station_name_missing")
            if any(len(json.loads(r[3]))!=1 for r in stops):issues.add("station_coordinate_review")
        complete=bool(name and origin and destination and stops and all(r[2] for r in stops)
                      and "invalid_or_missing_departures" not in issues)
        status=("filled_needs_review" if issues else "archive_filled") if complete else "incomplete"
        info.update(line_name=name,origin_name=origin,destination_name=destination,status=status,
                    issues=sorted(issues),v6_evidence=evidence)
        db.execute("UPDATE dossiers SET line_name=?,origin_name=?,destination_name=?,status=?,evidence=? WHERE id=?",
            (name,origin,destination,status,json.dumps(info,ensure_ascii=False),did))
        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
        db.executemany("INSERT INTO pending VALUES(?,?)",((did,r) for r in sorted(issues)))
        if status=="incomplete" or "exact_operating_name_review" in issues:
            days=db.execute("SELECT service_date,count(*),min(departure),max(departure) FROM plans WHERE dossier_id=? GROUP BY service_date ORDER BY service_date",(did,)).fetchall()
            queue.append({"dossier":did,"line_id":lid,"segment_id":seg,"line_name":name,
                "exact_official_names":sorted(raw_names[key]),"parent_names":sorted(parents[lid]),
                "origin_code":o,"origin_name":origin,"origin_candidates":sorted(raw_labels[o]|global_labels[o]),
                "destination_code":d,"destination_name":destination,"destination_candidates":sorted(raw_labels[d]|global_labels[d]),
                "known_ordered_stops":[{"position":p,"options":[{"id":s,"names":sorted(ns)} for s,ns in sorted(v.items())]} for p,v in sorted(groups[key].items())],
                "daily":[{"date":day,"count":n,"first":first,"last":last} for day,n,first,last in days],
                "status":status,"issues":sorted(issues)})
    return stats,queue


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","output","queue"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    paths=[v.resolve() for v in (a.legacy,a.input,a.output,a.queue)]
    if len(set(paths))!=4 or a.output.exists() or a.queue.exists():p.error("distinct input and new outputs required")
    assert aligned(("a","b","c"),{2:{"a":set()},3:{"b":set()},4:{"c":set()}})==(2,3)
    assert aligned(("a","b","c"),{2:{"a":set()},4:{"c":set()}}) is None
    assert aligned(("a","b","c"),{2:{"a":set()},3:{"x":set()},4:{"c":set()}}) is None
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as legacy,closing(ro(a.input)) as src,closing(sqlite3.connect(a.output)) as db:
            legacy.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished input required")
            src.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats,queue=run(db,legacy)
                assert db.execute("SELECT count(*) FROM plans").fetchone()[0]==before
                assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
                assert not db.execute("PRAGMA foreign_key_check").fetchone()
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','6')")
            summary={"changes":dict(stats),"status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
                "paths_filled":db.execute("SELECT count(DISTINCT dossier_id) FROM stops").fetchone()[0],
                "plans":before,"pending":dict(db.execute("SELECT reason,count(*) FROM pending GROUP BY reason")),
                "worklist_modes":len(queue),"worklist_parent_ids":len({r["line_id"] for r in queue})}
        with a.queue.open("x",encoding="utf8") as f:json.dump(queue,f,ensure_ascii=False,indent=2)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        print("PRIORITY_ROUTE_DETAILS")
        for r in queue:
            if r["line_id"] in ("3","100006","200328","500608","19020","10540","10541","108031","11188","2026"):
                print(json.dumps({k:v for k,v in r.items() if k not in ("known_ordered_stops","daily","origin_candidates","destination_candidates")},ensure_ascii=False))
        print("ROUTE_DOSSIER_V6_OK",a.output,a.queue)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":main()
