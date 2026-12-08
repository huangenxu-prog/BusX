"""Archive-only recovery from independent raw source snapshots.
No network, no production writes, no preference for snapshot age or ID length.
"""
import argparse
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro, ident
from busx_route_dossier_v5 import sources
from busx_dossier_event_verify import read_rows, possible, filter_for_analysis
from busx_dossier_official_fill import previous_paths, select
from busx_detail import norm


def index(rows, keys):
    out=defaultdict(lambda:defaultdict(set))
    for r in rows:
        key=ident(r.get("line_id")),ident(r.get("segmentid"))
        if key not in keys:continue
        s,q,rid=map(ident,(r.get("station_id"),r.get("station_dual_order"),r.get("id")))
        try:p=int(r.get("station_number"))
        except (TypeError,ValueError):continue
        if not s or not rid or not 1<=p<999:continue
        sig=json.dumps({k:v for k,v in r.items() if k not in ("id","station_number")},sort_keys=True,ensure_ascii=False)
        out[key][rid].add((p,s,q,sig))
    return out


def snapshots(source,root,keys):
    result={};seen=set();inventory=[]
    def add(rows,label):
        data=index(rows,keys)
        # Deduplicate relevant evidence, not the path or filename.
        canon=[(k,[(rid,sorted(v)) for rid,v in sorted(g.items())]) for k,g in sorted(data.items())]
        digest=hashlib.sha256(json.dumps(canon,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        duplicate=digest in seen
        inventory.append({"source":label,"digest":digest,"matching_pairs":len(data),"duplicate":duplicate})
        if not duplicate:
            seen.add(digest);result[digest]=data
    p=source/"relations_clean.json"
    if p.is_file():
        add(json.loads(p.read_bytes()),str(p))
    for p in sorted(root.glob("*/stage.db")):
        with closing(ro(p)) as c:
            c.execute("BEGIN")
            for digest, in c.execute("SELECT digest FROM snapshots WHERE kind='relations'"):
                add((json.loads(raw) for raw, in c.execute("SELECT payload FROM raw_rows WHERE digest=?",(digest,))),str(p)+":"+digest)
    if not result:raise ValueError("no official source snapshots found")
    return result,inventory


def event_gaps(db,rawgroups,events):
    out=[]
    rows=db.execute("""SELECT id,line_id,segment_id,line_name FROM dossiers
        WHERE line_id='100006' AND id IN (10,12,14)""").fetchall()
    for did,lid,seg,name in rows:
        review=db.execute("SELECT payload FROM official_path_review WHERE dossier_id=?",(did,)).fetchone()
        if not review:continue
        ev=json.loads(review[0]);start,end=ev["event_window"]
        for path in ev["paths"]:
            qs=path["event_station_ids"];ss=path["stations"]
            days=path["station_event_coverage"].get("1",{})
            if not days:continue
            missing=set.intersection(*(set(d["unobserved_positions"]) for d in days.values()))
            for p in sorted(missing):
                s,q=ss[p-1],qs[p-1]
                alt=set()
                for (parent,segment),g in rawgroups.items():
                    if parent!=lid:continue
                    for rr in g.values():
                        for n,st,dual,sig in rr:
                            if st==s and dual:
                                alt.add((segment,dual,json.loads(sig).get("station_name") or ""))
                codes=sorted({x[1] for x in alt}|{q})
                marks=",".join("?" for x in codes)
                counts=list(events.execute("SELECT station,direction,count(*) FROM events WHERE line_id=? AND event_time>=? AND event_time<? AND station IN ("+marks+") GROUP BY station,direction",(lid,start,end,*codes)))
                out.append({"dossier":did,"name":name,"segment":seg,"position":p,
                    "station_id":s,"expected_event_id":q,"same_physical_station_relations":sorted(alt),
                    "event_counts":counts})
    return out


def run(db,legacy,events,source,root):
    rawgroups,_=read_rows(legacy)
    names,parents,groups,labels,coords,master,mastercoords,details,revisions=sources(legacy)
    rows=db.execute("""SELECT id,line_id,segment_id,origin_code,destination_code,line_name,
        origin_name,destination_name,status,evidence FROM dossiers
        WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id) ORDER BY id""").fetchall()
    keys={(r[1],r[2]) for r in rows}
    versions,inventory=snapshots(source,root,keys)
    stats=Counter();todo=[]
    db.execute("""CREATE TABLE dossier_snapshot_evidence(
        dossier_id INTEGER PRIMARY KEY REFERENCES dossiers(id),payload TEXT NOT NULL)""")
    for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
        key=lid,seg;info=json.loads(raw)
        previous=previous_paths(db,did,info)
        prior=possible(rawgroups[key],o,d)
        opts=defaultdict(list)
        for digest,data in versions.items():
            for seq,parts in possible(data.get(key,{}),o,d).items():
                opts[seq].append({"snapshot":digest,"partitions":sorted(parts)})
        path,reason=select(opts,previous|{tuple(s for s,q in seq) for seq in prior})
        issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        if not reason and tuple(path) in {tuple(s for s,q in seq) for seq in prior}:
            reason="already_known_path_not_new_evidence"
        if not reason and ("catalogue_retired" in issues or names[key]!={name}):
            reason="identity_review"
        def station(s):
            vals=labels[key][s];global_=master[s]
            # Include source-specific labels for the same physical ID, without
            # transferring names between different IDs.
            for data in versions.values():
                for rr in data.get(key,{}).values():
                    for p,st,q,sig in rr:
                        if st==s:
                            n=json.loads(sig).get("station_name")
                            if n:vals.add(str(n).strip())
            if len(vals)==1 and (not global_ or norm(next(iter(vals))) in {norm(x) for x in global_}):
                return next(iter(vals))
            if len(global_)==1:return next(iter(global_))
            return None
        if not reason:
            ss=[station(s) for s in path]
            if not all(ss) or not origin or not destination or norm(ss[0])!=norm(origin) or norm(ss[-1])!=norm(destination):
                reason="station_or_endpoint_name_review"
        evidence={"paths":[{"stations":[s for s,q in seq],"event_station_ids":[q for s,q in seq],"sources":v} for seq,v in sorted(opts.items())]}
        if reason:
            stats[reason]+=1
            todo.append({"id":did,"line_id":lid,"segment_id":seg,"name":name,"from":origin,"to":destination,
                         "origin_code":o,"destination_code":d,"reason":reason,"snapshots_with_paths":len(opts)})
            evidence["decision"]=reason
        else:
            stops=[(i,s,n,json.dumps(sorted(coords[key][s] or mastercoords[s])))
                   for i,(s,n) in enumerate(zip(path,ss),1)]
            db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*r) for r in stops))
            issues.discard("path_missing")
            issues.add("official_snapshot_candidate_review")
            if any(len(json.loads(r[3]))!=1 for r in stops):issues.add("station_coordinate_review")
            status="incomplete" if "invalid_or_missing_departures" in issues else "filled_needs_review"
            evidence["decision"]="new_snapshot_path_candidate"
            info.update(status=status,issues=sorted(issues),snapshot_evidence=evidence)
            db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
            db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
            db.executemany("INSERT INTO pending VALUES(?,?)",((did,x) for x in sorted(issues)))
            stats["paths_added"]+=1
        db.execute("INSERT INTO dossier_snapshot_evidence VALUES(?,?)",(did,json.dumps(evidence,ensure_ascii=False)))
    return stats,todo,inventory,event_gaps(db,rawgroups,events)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","events","source","analysis","output","worklist"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if len({x.resolve() for x in (a.legacy,a.input,a.events,a.output,a.worklist)})!=5 or a.output.exists() or a.worklist.exists():p.error("distinct new outputs required")
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as legacy,closing(ro(a.input)) as old,closing(ro(a.events)) as events,closing(sqlite3.connect(a.output)) as db:
            legacy.execute("BEGIN");events.execute("BEGIN");filter_for_analysis(events)
            if old.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):raise ValueError("unpublished input required")
            old.backup(db);db.execute("PRAGMA foreign_keys=ON")
            plans=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            before=dict(db.execute("SELECT dossier_id,count(*) FROM stops GROUP BY dossier_id"))
            with db:
                stats,todo,inventory,gaps=run(db,legacy,events,a.source,a.analysis)
                after=dict(db.execute("SELECT dossier_id,count(*) FROM stops GROUP BY dossier_id"))
                if any(after.get(k)!=v for k,v in before.items()) or db.execute("SELECT count(*) FROM plans").fetchone()[0]!=plans:raise ValueError("existing data changed")
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','13')")
            summary={"changes":dict(stats),"snapshot_files":len(inventory),
                "distinct_relevant_snapshots":len({r["digest"] for r in inventory}),
                "paths_filled":len(after),"remaining_paths":len(todo),
                "status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),"plans":plans}
        with a.worklist.open("x",encoding="utf8") as f:json.dump({"remaining":todo,"snapshots":inventory,"six_route_event_gaps":gaps},f,ensure_ascii=False,indent=2)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        for r in gaps:print(json.dumps(r,ensure_ascii=False))
        print("ROUTE_DOSSIER_V13_OK",a.output,a.worklist)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":main()
