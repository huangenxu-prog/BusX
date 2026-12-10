"""V19: exact 25 dossier targets from endpoint identity report; unpublished copy only."""
import argparse
import datetime as dt
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from busx_route_dossier import ro
from busx_detail import norm

DECISION = "编号格式问题，可继续恢复"

def ident(value):
    # Only a textual integral decimal suffix is canonicalized. No float
    # conversion, prefix stripping, zero padding or shortened-ID guessing.
    if value is None or isinstance(value, (float, bool)):
        return ""
    s = str(value).strip()
    m = re.fullmatch(r"([0-9]+)\.0+", s)
    return m.group(1) if m else s

def candidates(records, starts, ends):
    """Collect actual departure-to-arrival sequences, no skipped unknown stop."""
    groups = defaultdict(set)
    for vehicle, direction, raw, kind, stamp in records:
        if not vehicle or direction not in ("1","2") or kind not in ("1","2"):
            continue
        try:
            t = dt.datetime.fromisoformat(stamp)
        except (ValueError, TypeError):
            continue
        if t.tzinfo is not None:
            continue
        groups[vehicle,direction,t.date().isoformat()].add((t,ident(raw),kind))
    out = defaultdict(list)
    for (vehicle,direction,day), rows in groups.items():
        start = None
        seq = []
        last = None
        for t,q,kind in sorted(rows):
            if not q:
                start = None
                continue
            if q in starts and kind == "2":
                start = t
                seq = [q]
                last = t
                continue
            if start is None:
                continue
            if t < last or t-start > dt.timedelta(hours=4):
                start = None
                continue
            if q == seq[-1]:
                continue
            if kind != "1":
                # An unexpected departure indicates missing arrival evidence.
                start = None
                continue
            if t <= last or q in seq:
                start = None
                continue
            seq.append(q)
            last = t
            if q in ends:
                out[tuple(seq)].append((day,direction,vehicle,start.isoformat()))
                start = None
    return out

def relation_data(db, line_ids):
    by_pair = defaultdict(lambda: defaultdict(set))
    by_line = defaultdict(lambda: defaultdict(set))
    names = defaultdict(set)
    coords = defaultdict(set)
    raw_ids = defaultdict(set)
    # Index only the selected parent lines. Siblings are used solely to detect
    # identity ambiguity, not to audit or modify any other dossier.
    for oid,payload in db.execute("SELECT segment_id,payload FROM official_relations"):
        r = json.loads(payload, parse_float=str)
        lid,seg,st,q = map(ident,(r.get("line_id"),r.get("segmentid"),
                                  r.get("station_id"),r.get("station_dual_order")))
        if lid not in line_ids or seg != ident(oid) or not st or not q or q in ("0","999"):
            continue
        by_pair[lid,seg][q].add(st)
        by_line[lid][q].add(st)
        raw_ids[lid,seg,q].add(str(r.get("station_dual_order")))
        n = str(r.get("station_name") or "").strip()
        if n:
            names[lid,seg,st].add(n)
        try:
            lat,lon = float(r["lat"]),float(r["lon"])
            if 29<=lat<=31 and 119<=lon<=122:
                coords[lid,seg,st].add((lat,lon))
        except (ValueError,TypeError,KeyError):
            pass
    return by_pair,by_line,names,coords,raw_ids

def event_rows(db,lid,start,end):
    has = db.execute("SELECT 1 FROM sqlite_master WHERE name='event_conflicts'").fetchone()
    conflict = " AND NOT EXISTS (SELECT 1 FROM event_conflicts c WHERE c.id=e.id)" if has else ""
    # The exact line key is authoritative; .0 variants are explicitly checked
    # only as alternate encodings of an integral ID.
    q = """SELECT vehicle,direction,station,event_type,event_time
           FROM events e WHERE line_id IN (?,?) AND event_time>=? AND event_time<?"""+conflict
    return db.execute(q,(lid,lid+".0",start,end)).fetchall()

def unique_label(values, fallback):
    if values and len({norm(x) for x in values}) == 1:
        return sorted(values)[0]
    if not values and fallback and len({norm(x) for x in fallback}) == 1:
        return sorted(fallback)[0]
    return None

def select_path(row, records, pair, parent, sibling_maps):
    did,lid,seg,o,d,*_ = row
    starts={q for q,ss in pair.items() if ss=={o} and parent[q]=={o}}
    ends={q for q,ss in pair.items() if ss=={d} and parent[q]=={d}}
    seen={ident(r[2]) for r in records}
    report={"origin_event_ids":sorted(starts),"destination_event_ids":sorted(ends),
            "origin_observed":sorted(starts & seen),"destination_observed":sorted(ends & seen),
            "observed_event_rows":len(records),"candidates":[]}
    if not starts or not ends:
        return None,"endpoint_not_unique_in_exact_segment",report
    if not (starts & seen and ends & seen):
        return None,"endpoint_event_not_observed",report
    if starts & ends:
        return None,"endpoint_identity_overlap",report
    matches=candidates(records,starts,ends)
    accepted=defaultdict(list)
    for dual, evidence in sorted(matches.items()):
        days=sorted({x[0] for x in evidence})
        directions=sorted({x[1] for x in evidence})
        mapped=all(len(pair.get(q,set()))==1 and pair[q]==parent.get(q) for q in dual)
        physical=tuple(next(iter(pair[q])) for q in dual) if mapped else ()
        siblings=[]
        if physical:
            for other,mp in sibling_maps.items():
                if other!=seg and all(mp.get(q)=={s} for q,s in zip(dual,physical)):
                    siblings.append(other)
        item={"event_ids":list(dual),"physical_ids":list(physical),"dates":days,
              "directions":directions,"observed_sequences":len(set(evidence)),
              "other_segments_with_same_event_path":siblings}
        report["candidates"].append(item)
        if physical and physical[0]==o and physical[-1]==d and len(set(physical))==len(physical):
            accepted[physical].append((item,evidence))
    if len(accepted)!=1:
        return None,"no_unique_physical_path" if not accepted else "multiple_observed_physical_paths",report
    physical, options=next(iter(accepted.items()))
    # A competing complete but unmapped sequence is not silently discarded.
    if any(not x["physical_ids"] for x in report["candidates"]):
        return None,"unmapped_competing_sequence",report
    evidence={e for item,es in options for e in es}
    if len({e[0] for e in evidence})<2 or len({e[1] for e in evidence})!=1:
        return None,"insufficient_two_day_direction_evidence",report
    if any(x["other_segments_with_same_event_path"] for x,_ in options):
        return None,"shared_segment_identity_review",report
    return physical,None,report

def self_test():
    a,b,c="2019040101437","2019040101441","2019040101460"
    assert ident(a+".0")==a and ident("001")=="001" and ident(float(a))==""
    events=[("v","1",q,k,f"2026-12-{day} 08:0{i}:00")
            for day in ("04","05") for i,(q,k) in enumerate(((a+".0","2"),(b,"1"),(c,"1")))]
    m={a:{"A"},b:{"B"},c:{"C"}}
    row=(1,"L","S","A","C")
    assert select_path(row,events,m,m,{"S":m})[0]==("A","B","C")
    assert select_path(row,events,m,m,{"S":m,"T":m})[1]=="shared_segment_identity_review"
    assert select_path(row,events[:3],m,m,{"S":m})[1]=="insufficient_two_day_direction_evidence"
    assert select_path(row,events,{a:{"A"},c:{"C"}},m,{})[0] is None

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--input",type=Path,default=Path("/opt/busx-official-plans/route_dossiers_v18.sqlite3"))
    p.add_argument("--output",type=Path,default=Path("/opt/busx-official-plans/route_dossiers_v19.sqlite3"))
    p.add_argument("--report",type=Path,default=Path("/opt/busx-tianditu/endpoint-identity-final.json"))
    p.add_argument("--results",type=Path,default=Path("/opt/busx-tianditu/v19-recovery.json"))
    p.add_argument("--events",type=Path,default=Path("/opt/busx-core/data/city_events.db"))
    p.add_argument("--start",default="2026-12-04")
    p.add_argument("--end",default="2026-12-11")
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args();self_test()
    if a.self_test:
        print("V19_TEST_OK");return
    if not 2<=(dt.date.fromisoformat(a.end)-dt.date.fromisoformat(a.start)).days<=7:
        p.error("expected 2-7 calendar days")
    report=json.loads(a.report.read_text())
    selected=[r for r in report if r.get("decision")==DECISION]
    ids={r["id"] for r in selected}
    if len(selected)!=25 or len(ids)!=25:
        p.error("expected exactly 25 unique report dossiers")
    if a.output.exists() or a.results.exists() or len({x.resolve() for x in (a.legacy,a.input,a.output,a.report,a.results,a.events)})!=6:
        p.error("new distinct output and report required")
    results=[]
    created=False
    try:
        with closing(ro(a.input)) as src,closing(ro(a.legacy)) as legacy,closing(ro(a.events)) as events:
            src.execute("BEGIN");legacy.execute("BEGIN");events.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):
                raise ValueError("input must be unpublished")
            marks=",".join("?" for _ in ids)
            rows=src.execute("SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status,evidence FROM dossiers WHERE id IN ("+marks+") ORDER BY id",sorted(ids)).fetchall()
            by_id={r["id"]:r for r in selected}
            if len(rows)!=25:
                raise ValueError("report identities missing")
            for row in rows:
                did,lid,seg,o,d,*_=row;r=by_id[did]
                if (lid,seg,o,d)!=(r["line_id"],r["segment_id"],r["origin"],r["destination"]):
                    raise ValueError("report/V18 identity mismatch: "+str(did))
            by_pair,by_line,names,coords,raw_ids=relation_data(legacy,{r[1] for r in rows})
            master_names=defaultdict(set);master_coords=defaultdict(set)
            wanted={s for mp in by_pair.values() for ss in mp.values() for s in ss}
            for sid,name,lat,lon in legacy.execute("SELECT official_id,name,latitude,longitude FROM busx_stations"):
                sid=ident(sid)
                if sid not in wanted:continue
                if name:master_names[sid].add(name)
                try:
                    lat,lon=float(lat),float(lon)
                    if 29<=lat<=31 and 119<=lon<=122:master_coords[sid].add((lat,lon))
                except (ValueError,TypeError):pass
            with a.output.open("xb"):pass
            created=True
            with closing(sqlite3.connect(a.output)) as db:
                src.backup(db);db.execute("PRAGMA foreign_keys=ON")
                counts=Counter();cache={}
                with db:
                    for row in rows:
                        did,lid,seg,o,d,name,origin,dest,status,raw=row
                        result={"id":did,"line_id":lid,"segment_id":seg,"name":name}
                        issues={x[0] for x in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
                        if db.execute("SELECT 1 FROM stops WHERE dossier_id=?",(did,)).fetchone():
                            reason="existing_path_preserved";path=None;ev={}
                        elif "catalogue_retired" in issues:
                            reason="retired_review";path=None;ev={}
                        else:
                            if lid not in cache:cache[lid]=event_rows(events,lid,a.start,a.end)
                            pair=by_pair[lid,seg];parent=by_line[lid]
                            sib={s:mp for (l,s),mp in by_pair.items() if l==lid}
                            path,reason,ev=select_path(row,cache[lid],pair,parent,sib)
                            ev["original_relation_event_ids"]={q:sorted(raw_ids[lid,seg,q]) for q in ev["origin_event_ids"]+ev["destination_event_ids"]}
                        if path:
                            stops=[]
                            for i,s in enumerate(path,1):
                                n=unique_label(names[lid,seg,s],master_names[s])
                                xy=coords[lid,seg,s] or master_coords[s]
                                stops.append((did,i,s,n,json.dumps(sorted(xy))))
                            if any(not s[3] or len(json.loads(s[4]))!=1 for s in stops):
                                reason="station_name_or_coordinate_unresolved"
                            else:
                                # Do not overwrite conflicting official endpoint names.
                                if not origin or not dest:
                                    reason="endpoint_name_missing"
                                elif norm(stops[0][3])!=norm(origin) or norm(stops[-1][3])!=norm(dest):
                                    reason="endpoint_name_alias_review"
                        if path and not reason:
                            info=json.loads(raw)
                            prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
                            prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
                            if prior and prior!={path}:
                                reason="prior_path_conflict"
                        if path and not reason:
                            db.executemany("INSERT INTO stops(dossier_id,position,station_id,name,coordinates) VALUES(?,?,?,?,?)",stops)
                            issues.difference_update(("path_missing","path_conflict","station_name_missing","station_coordinate_review"))
                            issues.add("v19_observed_path_candidate_review")
                            status="filled_needs_review" if name and origin and dest and "invalid_or_missing_departures" not in issues else "incomplete"
                            info.update(status=status,issues=sorted(issues),v19_evidence=ev)
                            db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
                            db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
                            db.executemany("INSERT INTO pending(dossier_id,reason) VALUES(?,?)",((did,x) for x in sorted(issues)))
                            reason="restored_candidate";counts["stops_added"]+=len(stops)
                        counts[reason]+=1
                        result.update(result=reason,evidence=ev)
                        results.append(result)
                        print("V19",did,lid,seg,reason,flush=True)
                    db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','19')")
                    # Compare all non-target rows and all plans against read-only V18.
                    db.execute("ATTACH DATABASE ? AS original",(a.input.resolve().as_uri()+"?mode=ro",))
                    for table in ("dossiers","stops","pending","plans"):
                        key="id" if table=="dossiers" else "dossier_id"
                        where="" if table=="plans" else " WHERE "+key+" NOT IN ("+marks+")"
                        params=[] if table=="plans" else sorted(ids)
                        for left,right in (("main","original"),("original","main")):
                            q=f"SELECT 1 FROM (SELECT * FROM {left}.{table}{where} EXCEPT SELECT * FROM {right}.{table}{where}) LIMIT 1"
                            if db.execute(q,params+params).fetchone():
                                raise ValueError("unexpected change: "+table)
                    if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                        raise ValueError("integrity")
                summary={"targets":25,"counts":dict(counts),"publication":"disabled","source":str(a.events),"event_window":[a.start,a.end],"results":results}
        with a.results.open("x",encoding="utf8") as f:json.dump(summary,f,ensure_ascii=False,indent=2)
        print(json.dumps({k:v for k,v in summary.items() if k!="results"},ensure_ascii=False))
        print("ROUTE_DOSSIER_V19_OK",a.output,a.results)
    except BaseException:
        if created:a.output.unlink(missing_ok=True)
        raise

if __name__=="__main__":
    main()
