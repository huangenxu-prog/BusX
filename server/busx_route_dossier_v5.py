"""Incremental offline dossier repair. No production writes or network requests."""
import argparse
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from collections import defaultdict, Counter
from busx_route_dossier import ident, ro
from busx_route_dossier_v2 import interval
from busx_detail import norm, validate


def one(items):
    values={x for x in items if x}
    return next(iter(values)) if len(values)==1 else None


def route_label(s):
    return norm(s).upper().removesuffix("路")


def ordered_match(groups, detail):
    """Resolve every detail stop to exactly one official physical station at its position."""
    seq=[]
    for i, name in enumerate(detail,1):
        choices={st for st,labels in groups.get(i,{}).items() if norm(name) in labels}
        if len(choices)!=1:return None
        seq.append(next(iter(choices)))
    return tuple(seq) if len(seq)>=2 else None


def sources(c):
    raw_names=defaultdict(set)
    parent_names=defaultdict(set)
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(set)))
    labels=defaultdict(lambda:defaultdict(set))
    coordinates=defaultdict(lambda:defaultdict(set))
    details=defaultdict(list)
    for oid,payload in c.execute("SELECT segment_id,payload FROM official_lines"):
        r=json.loads(payload)
        lid,seg=ident(r.get("line_id")),ident(r.get("id"))
        name=str(r.get("line_name") or "").strip()
        if lid and seg and seg==ident(oid) and name:
            raw_names[lid,seg].add(name);parent_names[lid].add(name)
    for oid,payload in c.execute("SELECT segment_id,payload FROM official_relations"):
        r=json.loads(payload)
        lid,seg,st=map(ident,(r.get("line_id"),r.get("segmentid"),r.get("station_id")))
        if not lid or not seg or seg!=ident(oid) or not st:continue
        key=lid,seg
        name=str(r.get("station_name") or "").strip()
        if name:labels[key][st].add(name)
        try:
            p=int(r["station_number"])
            if 1<=p<999 and name:groups[key][p][st].add(norm(name))
        except (TypeError,ValueError,KeyError):pass
        try:
            xy=(float(r["lat"]),float(r["lon"]))
            if 29<=xy[0]<=31 and 119<=xy[1]<=122:coordinates[key][st].add(xy)
        except (TypeError,ValueError,KeyError):pass
    global_labels=defaultdict(set)
    global_coords=defaultdict(set)
    for st,name,lat,lon in c.execute("SELECT official_id,name,latitude,longitude FROM busx_stations"):
        st=ident(st)
        if name:global_labels[st].add(str(name).strip())
        try:
            xy=(float(lat),float(lon))
            if 29<=xy[0]<=31 and 119<=xy[1]<=122:global_coords[st].add(xy)
        except (TypeError,ValueError):pass
    for source,payload in c.execute("SELECT realtime_line_id,payload FROM verified_routes"):
        try:
            d=validate(source,json.loads(payload))
            if any(str(s["order"])=="999" for s in d["stations"]):continue
            names=[s["sn"] for s in d["stations"]]
            details[route_label(d["line"]["name"])].append((source,names))
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError):continue
    revisions=defaultdict(list)
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_official_current'").fetchone():
        for sid,payload,lid,seg in c.execute("""
            SELECT r.segment_id,r.payload,l.official_id,s.official_id
            FROM busx_official_current r JOIN busx_segments s ON s.id=r.segment_id
            JOIN busx_lines l ON l.id=s.line_id
        """):
            r=json.loads(payload);key=ident(lid),ident(seg)
            if ident(r.get("segment_id"))!=key[1] or ("line_id" in r and ident(r["line_id"])!=key[0]):continue
            if r.get("operating_status","current")!="current":continue
            ss=r.get("stops",[])
            if len(ss)<2 or [s.get("position") for s in ss]!=list(range(1,len(ss)+1)):continue
            seq=tuple(ident(s.get("station_id")) for s in ss)
            if not all(seq) or any(not norm(s.get("station_name")) for s in ss):continue
            revisions[key].append((sid,seq))
            for st,s in zip(seq,ss):labels[key][st].add(s["station_name"])
    return raw_names,parent_names,groups,labels,coordinates,global_labels,global_coords,details,revisions


def repair(db, evidence):
    raw_names,parent_names,groups,labels,coordinates,global_labels,global_coords,details,revisions=evidence
    counts=Counter()
    for did,lid,seg,o,d,name,origin,destination,status,raw in db.execute("""
        SELECT id,line_id,segment_id,origin_code,destination_code,line_name,
               origin_name,destination_name,status,evidence FROM dossiers ORDER BY id
    """).fetchall():
        key=lid,seg
        info=json.loads(raw)
        issues={r[0] for r in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
        old_issues=set(issues)
        before=(name,origin,destination)
        old_stops=db.execute("SELECT position,station_id,name,coordinates FROM stops WHERE dossier_id=? ORDER BY position",(did,)).fetchall()
        old_seq=tuple(s[1] for s in old_stops)
        provenance={}
        # Exact-pair names override neither a conflicting current name nor another variant.
        exact=one(raw_names[key])
        if not name and exact:
            name=exact;provenance["line_name"]="exact_official_pair"
        elif not name and groups[key] and one(parent_names[lid]):
            name=one(parent_names[lid]);provenance["line_name"]="unique_parent_name_candidate"
            issues.add("line_name_candidate_review")
        if exact and name and norm(exact)!=norm(name):
            provenance["official_name_candidate"]=exact
            issues.add("line_name_conflict")
        def station(st):
            local=labels[key][st]
            global_=global_labels[st]
            if local and len({norm(x) for x in local})==1:
                n=sorted(local)[0]
                if not global_ or norm(n) in {norm(x) for x in global_}:
                    return n
            return one(global_)
        if not origin and station(o):
            origin=station(o);provenance["origin"]="official_station_or_exact_relation"
        if not destination and station(d):
            destination=station(d);provenance["destination"]="official_station_or_exact_relation"
        if name:issues.discard("line_name_missing")
        if origin and destination:issues.discard("endpoint_name_missing")
        # Reuse the existing full detail cache, but every stop must resolve to
        # the exact official pair and original order. No name-only route copying.
        matches={}
        names=set(raw_names[key])
        if name:names.add(name)
        for label in {route_label(n) for n in names}:
            for sid,ns in details[label]:
                full=ordered_match(groups[key],ns)
                sub=interval(full,o,d) if full else None
                if sub:matches["ordered_detail:"+sid]=sub
        official={}
        for sid,full in revisions[key]:
            sub=interval(full,o,d)
            if sub:official["explicit_official_revision:"+sid]=sub
        corroborators={**matches,**official}
        options=set(corroborators.values())
        chosen=next(iter(options)) if len(options)==1 else None
        old_paths={tuple(v) for v in info.get("path_sources",{}).values() if v}
        if len(options)>1:
            issues.add("supplementary_path_conflict")
        if chosen and old_seq and old_seq!=chosen:
            issues.add("path_version_review")
        if chosen and not old_seq and "catalogue_retired" not in issues:
            if old_paths and (chosen not in old_paths or len(old_paths)>1):
                issues.add("path_version_review")
            new=[]
            for i,st in enumerate(chosen,1):
                xy=coordinates[key][st] or global_coords[st]
                new.append((i,st,station(st),json.dumps(sorted(xy))))
            db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",((did,*s) for s in new))
            old_stops=new
            issues.discard("path_missing");issues.discard("path_conflict")
            issues.add("supplementary_path_candidate_review")
            counts["paths_added"]+=1
            provenance["path_sources"]={k:list(v) for k,v in corroborators.items()}
        if old_stops:
            repaired=[]
            for p,st,n,xy in old_stops:
                if not n and station(st):
                    n=station(st);counts["stop_names_added"]+=1
                if not json.loads(xy):
                    xy=json.dumps(sorted(coordinates[key][st] or global_coords[st]))
                repaired.append((p,st,n,xy))
                db.execute("UPDATE stops SET name=?,coordinates=? WHERE dossier_id=? AND position=?",(n,xy,did,p))
            old_stops=repaired
            if all(s[2] for s in old_stops):issues.discard("station_name_missing")
            else:issues.add("station_name_missing")
            if all(len(json.loads(s[3]))==1 for s in old_stops):issues.discard("station_coordinate_review")
            else:issues.add("station_coordinate_review")
        counts["line_names_added"]+=bool(not before[0] and name)
        counts["origins_added"]+=bool(not before[1] and origin)
        counts["destinations_added"]+=bool(not before[2] and destination)
        complete=bool(name and origin and destination and old_stops and all(s[2] for s in old_stops)
                      and "invalid_or_missing_departures" not in issues)
        new_status=("filled_needs_review" if issues else "archive_filled") if complete else "incomplete"
        info.update(line_name=name,origin_name=origin,destination_name=destination,
                    status=new_status,issues=sorted(issues),v5_evidence=provenance,
                    supplementary_path_candidates={k:list(v) for k,v in corroborators.items()})
        if before!=(name,origin,destination) or issues!=old_issues or new_status!=status:
            counts["dossiers_changed"]+=1
        db.execute("UPDATE dossiers SET line_name=?,origin_name=?,destination_name=?,status=?,evidence=? WHERE id=?",
                   (name,origin,destination,new_status,json.dumps(info,ensure_ascii=False),did))
        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
        db.executemany("INSERT INTO pending VALUES(?,?)",((did,r) for r in sorted(issues)))
    return counts


def self_test():
    g={1:{"a":{"甲"}},2:{"b":{"乙"},"x":{"丙"}},3:{"c":{"丁"}}}
    assert ordered_match(g,["甲","乙","丁"])==("a","b","c")
    assert ordered_match(g,["甲","不明","丁"]) is None
    assert ordered_match(g,["丁","乙","甲"]) is None
    g[2]["x"].add("乙")
    assert ordered_match(g,["甲","乙","丁"]) is None


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();self_test()
    if a.output.exists() or a.output.resolve() in (a.legacy.resolve(),a.input.resolve()):p.error("new output required")
    with a.output.open("xb"):pass
    try:
        with closing(ro(a.legacy)) as legacy,closing(ro(a.input)) as src,closing(sqlite3.connect(a.output)) as db:
            legacy.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):
                raise ValueError("unpublished dossier required")
            src.backup(db);db.execute("PRAGMA foreign_keys=ON")
            before=db.execute("SELECT count(*) FROM plans").fetchone()[0]
            with db:
                stats=repair(db,sources(legacy))
                assert db.execute("SELECT count(*) FROM plans").fetchone()[0]==before
                assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
                assert not db.execute("PRAGMA foreign_key_check").fetchone()
                db.execute("INSERT INTO metadata VALUES('repair_version','5')")
            summary={"changes":dict(stats),"dossiers":db.execute("SELECT count(*) FROM dossiers").fetchone()[0],
                "status":dict(db.execute("SELECT status,count(*) FROM dossiers GROUP BY status")),
                "names_filled":db.execute("SELECT count(*) FROM dossiers WHERE line_name IS NOT NULL").fetchone()[0],
                "endpoints_filled":db.execute("SELECT count(*) FROM dossiers WHERE origin_name IS NOT NULL AND destination_name IS NOT NULL").fetchone()[0],
                "paths_filled":db.execute("SELECT count(DISTINCT dossier_id) FROM stops").fetchone()[0],
                "plans":before,"pending":dict(db.execute("SELECT reason,count(*) FROM pending GROUP BY reason"))}
            print(json.dumps(summary,ensure_ascii=False,indent=2))
            print("ROUTE_DOSSIER_V5_OK",a.output)
    except BaseException:
        a.output.unlink(missing_ok=True);raise


if __name__=="__main__":
    main()
