"""Audit paired relation IDs and restore isolated station-order candidates.

The prefix relationship is observed evidence, not a date or revision number.
Never prefer a cohort on ID length alone. Preserve alternatives and source IDs.
No production changes, no external requests.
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


def pos(v):
    try:
        p=int(v)
        return p if 1<=p<999 else None
    except (ValueError,TypeError):return None


def read_rows(c):
    groups=defaultdict(lambda:defaultdict(set))
    stats=Counter()
    for oid,payload in c.execute("SELECT segment_id,payload FROM official_relations"):
        r=json.loads(payload)
        lid,seg,st,rid=map(ident,(r.get("line_id"),r.get("segmentid"),r.get("station_id"),r.get("id")))
        p=pos(r.get("station_number"))
        if not lid or not seg or seg!=ident(oid) or not st or not rid or p is None:
            stats["invalid_rows"]+=1;continue
        # The pair must agree on physical station and dual order. Compare the
        # other original fields separately, without assuming their semantics.
        dual=ident(r.get("station_dual_order"))
        signature=json.dumps({k:v for k,v in r.items() if k not in ("id","station_number")},sort_keys=True,ensure_ascii=False)
        groups[lid,seg][rid].add((p,st,dual,signature))
        stats["valid_rows"]+=1
    return groups,stats


def split(records):
    pairs=defaultdict(list)
    for short,rows in records.items():
        long="1"+short
        if not short.isdigit() or long not in records:continue
        for a in rows:
            for b in records[long]:
                if a[1:3]==b[1:3] and a[2]:
                    pairs[len(short),len(long)].append((short,a,long,b))
    return pairs


def cohort_paths(records, origin,destination):
    bypos=defaultdict(set);ids=defaultdict(set)
    for rid,row in records:
        p,st,dual,_=row
        bypos[p].add(st);ids[p,st].add(rid)
    starts=[p for p,s in bypos.items() if origin in s]
    ends=[p for p,s in bypos.items() if destination in s]
    result={}
    if not origin or not destination:return result
    for a in sorted(starts):
        for b in sorted(ends):
            if a>=b:continue
            if any(len(bypos.get(p,()))!=1 for p in range(a,b+1)):continue
            seq=tuple(next(iter(bypos[p])) for p in range(a,b+1))
            if seq[0]!=origin or seq[-1]!=destination:continue
            result[seq]={"start":a,"end":b,"relation_ids":[sorted(ids[p,s]) for p,s in zip(range(a,b+1),seq)]}
    return result


def candidates(records,origin,destination):
    result=[];pairs=split(records)
    # Distinct length families are examined separately. Two independent
    # physical stations are required before inferring cohort membership.
    for (a,b),pp in pairs.items():
        if len({x[1][1] for x in pp})<2:continue
        for side,length in (("short",a),("prefixed",b)):
            paired={(x[0],x[1]) if side=="short" else (x[2],x[3]) for x in pp}
            all_rows={(rid,row) for rid,rows in records.items() if len(rid)==length and rid.isdigit()
                      and (side=="short" or rid.startswith("1")) for row in rows}
            for scope,selected in (("paired_only",paired),("length_cohort",all_rows)):
                for seq,ev in cohort_paths(selected,origin,destination).items():
                    result.append({"family":f"{a}:{b}","side":side,"scope":scope,"stations":list(seq),
                                   "evidence":ev,"matched_pairs":len(pp)})
    return result


def self_test():
    def r(p,s,d):return (p,s,d,"same")
    rows={"6001":{r(1,"a","1")},"16001":{r(1,"a","1")},
          "6002":{r(2,"b","2")},"16002":{r(2,"b","2")},
          "6003":{r(3,"c","4")},"16003":{r(4,"c","4")},
          "16004":{r(3,"x","3")}}
    found=candidates(rows,"a","c")
    assert any(x["stations"]==["a","b","c"] and x["scope"]=="paired_only" for x in found)
    assert any(x["stations"]==["a","b","x","c"] and x["scope"]=="length_cohort" for x in found)
    assert not cohort_paths([("a",r(1,"a","1")),("c",r(3,"c","3"))],"a","c")
    assert not cohort_paths([("a",r(1,"a","1")),("b",r(2,"b","2")),("x",r(2,"x","2"))],"a","b")


def run(db,c):
    groups,stats=read_rows(c)
    raw,parents,ordered,labels,coords,master,mastercoords,details,revisions=sources(c)
    lengths=Counter();examples=[]
    for key,records in groups.items():
        pp=split(records)
        if not pp:continue
        stats["pairs_in_line_segment_groups"]+=1
        for family,rr in pp.items():
            lengths[f"{family[0]}:{family[1]}"]+=len(rr)
            stats["paired_record_comparisons"]+=len(rr)
            stats["same_other_fields"]+=sum(a[3]==b[3] for _,a,_,b in rr)
            stats["different_single_order"]+=sum(a[0]!=b[0] for _,a,_,b in rr)
    db.execute("""CREATE TABLE IF NOT EXISTS route_version_candidates(
        dossier_id INTEGER REFERENCES dossiers(id),candidate_no INTEGER,
        payload TEXT NOT NULL,PRIMARY KEY(dossier_id,candidate_no))""")
    remaining=Counter()
    for did,lid,seg,o,d,name,origin,destination,status,ev in db.execute("""
        SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status,evidence
        FROM dossiers WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id) ORDER BY id
    """).fetchall():
        key=lid,seg
        found=candidates(groups[key],o,d)
        if not found:
            remaining["no_complete_cohort"]+=1;continue
        db.executemany("INSERT INTO route_version_candidates VALUES(?,?,?)",
                       ((did,i,json.dumps(x,ensure_ascii=False)) for i,x in enumerate(found,1)))
        stats["dossiers_with_cohort_candidates"]+=1
        seqs={tuple(x["stations"]) for x in found}
        if lid=="100006":
            examples.append({"dossier":did,"name":name,"segment":seg,"from":origin,"to":destination,
                "cohorts":[{k:v for k,v in x.items() if k not in ("stations","evidence")}|{"stops":len(x["stations"])} for x in found],
                "distinct_paths":len(seqs)})
        info=json.loads(ev)
        issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
        prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
        if len(seqs)!=1:
            remaining["multiple_cohort_paths"]+=1;continue
        seq=next(iter(seqs))
        # One complete paired-only path is necessary. Inferred-length paths
        # alone stay as alternatives. Never override distinct prior evidence.
        if not any(x["scope"]=="paired_only" for x in found):
            remaining["only_inferred_cohort"]+=1;continue
        if prior and prior!={seq}:
            remaining["prior_path_disagrees"]+=1;continue
        if "catalogue_retired" in issues:
            remaining["retired_review"]+=1;continue
        def station(s):
            local=labels[key][s];global_=master[s]
            if len(local)==1 and (not global_ or norm(next(iter(local))) in {norm(n) for n in global_}):
                return next(iter(local))
            if len(global_)==1:return next(iter(global_))
            return None
        stops=[(i,s,station(s),json.dumps(sorted(coords[key][s] or mastercoords[s]))) for i,s in enumerate(seq,1)]
        db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*r) for r in stops))
        issues.discard("path_missing");issues.discard("path_conflict")
        issues.add("record_cohort_version_review")
        if any(not r[2] for r in stops):issues.add("station_name_missing")
        if any(len(json.loads(r[3]))!=1 for r in stops):issues.add("station_coordinate_review")
        status="filled_needs_review" if name and origin and destination and all(r[2] for r in stops) and "invalid_or_missing_departures" not in issues else "incomplete"
        info.update(status=status,issues=sorted(issues),cohort_evidence={"candidate_count":len(found),"current_version_verified":False})
        db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
        db.executemany("INSERT INTO pending VALUES(?,?)",((did,r) for r in sorted(issues)))
        stats["paths_added"]+=1
    return stats,lengths,remaining,examples


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();self_test()
    if len({x.resolve() for x in (a.legacy,a.input,a.output)})!=3 or a.output.exists():p.error("new output required")
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as c,closing(ro(a.input)) as src,closing(sqlite3.connect(a.output)) as db:
            c.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished dossier required")
            src.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats,lengths,remaining,examples=run(db,c)
                if db.execute("SELECT count(*) FROM plans").fetchone()[0]!=before:raise ValueError("plans changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','9')")
            print(json.dumps({"record_cohort_audit":dict(stats),"paired_id_length_families":dict(lengths),
               "status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
               "paths_filled":db.execute("SELECT count(DISTINCT dossier_id) FROM stops").fetchone()[0],
               "version_candidates_saved":db.execute("SELECT count(*) FROM route_version_candidates").fetchone()[0],
               "remaining":dict(remaining),"plans":before},ensure_ascii=False,indent=2))
            print("SIX_ROUTE_COHORT_EVIDENCE")
            for row in examples:print(json.dumps(row,ensure_ascii=False))
            print("ROUTE_DOSSIER_V9_OK",a.output)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":
    main()
