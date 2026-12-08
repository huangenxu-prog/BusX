"""Offline paired relation provenance audit and incremental dossier enrichment.

ID prefix is not a freshness marker. Require an independent ordered source
before using an unpaired cohort candidate. No live publication or writes.
"""
import argparse
import json
import sqlite3
from pathlib import Path
from collections import Counter, defaultdict
from contextlib import closing
from busx_route_dossier import ro, ident
from busx_route_dossier_v5 import sources, route_label
from busx_dossier_versions import read_rows, split, candidates, cohort_paths
from busx_detail import norm
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent/"core"))
from business_http import latest
from business_query import metadata


def field_audit(groups):
    different=Counter();order=Counter();examples=defaultdict(list)
    for key,records in groups.items():
        for pairs in split(records).values():
            for short,a,long,b in pairs:
                aa,bb=json.loads(a[3]),json.loads(b[3])
                order[str(b[0]-a[0])]+=1
                for k in aa.keys()|bb.keys():
                    if (k in aa)!=(k in bb) or aa.get(k)!=bb.get(k):
                        different[k]+=1
                        if len(examples[k])<2:
                            examples[k].append({"line":key[0],"segment":key[1],
                                "short":aa.get(k),"prefixed":bb.get(k)})
    return dict(different),dict(order),dict(examples)


def history_index(c):
    paths=defaultdict(list);labels=defaultdict(set)
    for did,label in c.execute("SELECT direction_id,label FROM route_labels"):
        labels[did].add(norm(label))
    counts=dict(c.execute("SELECT direction_id,count(*) FROM journeys GROUP BY direction_id"))
    for did,lid in c.execute("SELECT id,official_id FROM directions"):
        seq=tuple((ident(s),ident(q)) for s,q in c.execute("""
            SELECT physical_source_id,event_station_id FROM stops
            WHERE direction_id=? ORDER BY position
        """,(did,)))
        if len(seq)>=2 and all(s and q for s,q in seq) and counts.get(did,0):
            paths[ident(lid)].append((did,seq,labels[did],counts[did]))
    return paths


def slices(seq,o,d):
    for a,x in enumerate(seq):
        if x!=o:continue
        for b in range(a+1,len(seq)):
            if seq[b]==d:yield a,b,seq[a:b+1]


def options(records,o,d):
    result=defaultdict(list)
    for x in candidates(records,o,d):
        result[tuple(x["stations"])].append(x)
    # Examine raw ID-length families independently even if no pairing exists.
    # They are alternatives only, not accepted on ID length.
    lengths=defaultdict(set)
    for rid,rows in records.items():
        if rid.isdigit():
            for row in rows:lengths[len(rid)].add((rid,row))
    for length,rows in lengths.items():
        for seq,ev in cohort_paths(rows,o,d).items():
            result[seq].append({"scope":"raw_length_family","family":str(length),"evidence":ev})
    return result


def history_matches(seq, records, evidence, paths, name):
    out={}
    # Bind each occurrence to its original source record and dual-order ID.
    for ev in evidence:
        sets=[]
        for st,ids in zip(seq,ev["evidence"]["relation_ids"]):
            sets.append({q for rid in ids for p,s,q,sig in records.get(rid,()) if s==st and q})
        if len(sets)!=len(seq) or not all(sets):continue
        for did,path,names,count in paths:
            if norm(name) not in names:continue
            physical=tuple(s for s,q in path)
            for a,b,sub in slices(physical,seq[0],seq[-1]):
                if sub==seq and all(q in valid for (_,q),valid in zip(path[a:b+1],sets)):
                    out[did]=count
    return out


def detail_matches(seq,station_names,details):
    if any(not n for n in station_names):return []
    want=tuple(norm(n) for n in station_names)
    out=set()
    for source,names in details:
        names=tuple(map(norm,names))
        for a,b,sub in slices(names,want[0],want[-1]):
            if sub==want:out.add(source)
    return sorted(out)


def tests():
    assert list(slices(("a","b","c"),"a","c"))==[(0,2,("a","b","c"))]
    assert not list(slices(("a","b","c"),"c","a"))
    assert detail_matches(("a","b"),["甲","乙"],[("x",["前","甲","乙","后"])])==["x"]
    assert not detail_matches(("a","b"),["甲","乙"],[("x",["甲","丙","乙"])])
    assert not detail_matches(("a","b"),["甲",None],[("x",["甲","乙"])])


def run(db,source,hist):
    groups,rawstats=read_rows(source)
    diff,shift,examples=field_audit(groups)
    names,parents,ordered,labels,coords,master,mastercoords,details,revisions=sources(source)
    history=history_index(hist)
    stats=Counter();remaining=[];priority=[]
    db.execute("""CREATE TABLE IF NOT EXISTS cohort_verification(
        dossier_id INTEGER PRIMARY KEY REFERENCES dossiers(id),payload TEXT NOT NULL)""")
    for did,lid,seg,o,d,name,origin,destination,status,ev in db.execute("""
        SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,
        destination_name,status,evidence FROM dossiers
        WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id) ORDER BY id
    """).fetchall():
        key=lid,seg;records=groups[key]
        opts=options(records,o,d)
        def station(s):
            a=labels[key][s];b=master[s]
            if len(a)==1 and (not b or norm(next(iter(a))) in {norm(x) for x in b}):return next(iter(a))
            if len(b)==1:return next(iter(b))
            return None
        exact=names[key]=={name} if name else False
        detail_list=details[route_label(name)] if name and exact else []
        evidence=[]
        for seq,src in opts.items():
            ss=[station(s) for s in seq]
            hs=history_matches(seq,records,src,history[lid],name) if exact else {}
            ds=detail_matches(seq,ss,detail_list)
            evidence.append({"stations":list(seq),"names":ss,"cohort_sources":src,
                "historical_direction_candidates":hs,"ordered_detail_matches":ds})
        if lid=="100006":
            # Show the additional record(s) without a 19/20 pair, not just counts.
            paired={rid for pp in split(records).values() for a,x,b,y in pp for rid in (a,b)}
            extras=[]
            for rid,rr in records.items():
                if rid in paired:continue
                for p,s,q,sig in rr:
                    extras.append({"id":rid,"position":p,"dual":q,"station":s,"name":station(s)})
            priority.append({"id":did,"name":name,"segment":seg,"unpaired_records":extras,
                "paths":[{"stops":len(x["stations"]),"history":x["historical_direction_candidates"],
                          "detail":x["ordered_detail_matches"]} for x in evidence]})
        db.execute("INSERT INTO cohort_verification VALUES(?,?)",(did,json.dumps(evidence,ensure_ascii=False)))
        supported=[x for x in evidence if x["historical_direction_candidates"] or x["ordered_detail_matches"]]
        info=json.loads(ev)
        issues={x[0] for x in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        why=None
        if not opts:why="no_complete_raw_cohort"
        elif not supported:why="complete_cohort_without_independent_order_support"
        elif len(supported)!=1:why="multiple_independently_supported_paths"
        elif "catalogue_retired" in issues:why="retired_review"
        else:
            row=supported[0];seq=tuple(row["stations"])
            prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
            prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
            # Contrary evidence must be retained, not silently resolved.
            if prior and prior!={seq}:why="prior_path_disagrees"
        if why:
            stats[why]+=1
            remaining.append({"id":did,"line_id":lid,"name":name,"segment":seg,"from":origin,
                              "to":destination,"reason":why,"candidate_count":len(opts)})
            continue
        ss=row["names"]
        stops=[(i,s,n,json.dumps(sorted(coords[key][s] or mastercoords[s])))
               for i,(s,n) in enumerate(zip(seq,ss),1)]
        db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*x) for x in stops))
        issues.discard("path_missing");issues.discard("path_conflict")
        issues.add("independently_corroborated_cohort_review")
        if not all(ss):issues.add("station_name_missing")
        if any(len(json.loads(x[3]))!=1 for x in stops):issues.add("station_coordinate_review")
        status="filled_needs_review" if name and origin and destination and all(ss) and "invalid_or_missing_departures" not in issues else "incomplete"
        info.update(status=status,issues=sorted(issues),cohort_verification=row)
        db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
        db.executemany("INSERT INTO pending VALUES(?,?)",((did,x) for x in sorted(issues)))
        stats["paths_added"]+=1
    return stats,diff,shift,examples,priority,remaining


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","business","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();tests()
    if a.output.exists() or a.output.resolve() in (a.legacy.resolve(),a.input.resolve()):p.error("new output required")
    path,pointer=latest(a.business)
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as source,closing(ro(a.input)) as old,closing(ro(path)) as hist,closing(sqlite3.connect(a.output)) as db:
            source.execute("BEGIN");hist.execute("BEGIN")
            meta=metadata(hist)
            if any(meta.get(k)!=pointer.get(k) for k in ("start","end_exclusive","line_snapshot","relation_snapshot","counts")):raise ValueError("history snapshot mismatch")
            if old.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished input required")
            old.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats,diff,shift,examples,priority,remaining=run(db,source,hist)
                if db.execute("SELECT count(*) FROM plans").fetchone()[0]!=before:raise ValueError("plans changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','10')")
            print(json.dumps({"different_fields":diff,"single_order_shift_distribution":shift,
              "field_examples":examples,"changes":dict(stats),
              "status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
              "paths_filled":db.execute("SELECT count(DISTINCT dossier_id) FROM stops").fetchone()[0],
              "remaining_paths":len(remaining),"plans":before},ensure_ascii=False,indent=2))
            print("SIX_ROUTE_UNPAIRED_EVIDENCE")
            for x in priority:print(json.dumps(x,ensure_ascii=False))
            print("ROUTE_DOSSIER_V10_OK",a.output)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":
    main()
