"""Recover active empty catalogue paths into an isolated, unpublished preview.
Government relation IDs and multi-day full journey candidates must agree.
Masked vehicle IDs and incomplete collection are not proof of current service.
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from active_direction_quality import ro, norm, xy
from busx_dossier_versions import read_rows
from busx_dossier_event_verify import possible
from busx_maintenance import writer_lock
sys.path.insert(0,str(Path(__file__).resolve().parent/"core"))
from journeys import observed_candidates

def candidates(records,origin,destination,stations):
    result=defaultdict(set)
    starts=[s for s in {r[1] for rows in records.values() for r in rows}
            if len(stations[s])==1 and norm(stations[s][0][1])==norm(origin)]
    ends=[s for s in {r[1] for rows in records.values() for r in rows}
          if len(stations[s])==1 and norm(stations[s][0][1])==norm(destination)]
    for o in starts:
        for d in ends:
            for seq,parts in possible(records,o,d).items():
                if all(len(stations[s])==1 and stations[s][0][1] and xy(*stations[s][0][2:]) for s,_ in seq):
                    result[seq].update(parts)
    return result

def stage_candidates(groups,origin,destination,stations):
    out=defaultdict(set)
    for a in sorted(groups):
        for b in sorted(groups):
            if a>=b or not groups[a] or not groups[b]:continue
            starts=[(s,e) for s,e in groups[a] if len(stations[s])==1 and norm(stations[s][0][1])==norm(origin)]
            ends=[(s,e) for s,e in groups[b] if len(stations[s])==1 and norm(stations[s][0][1])==norm(destination)]
            if len(starts)!=1 or len(ends)!=1:continue
            if any(len(groups.get(p,()))!=1 for p in range(a+1,b)):continue
            seq=(starts[0],*(next(iter(groups[p])) for p in range(a+1,b)),ends[0])
            if len({e for s,e in seq})!=len(seq) or not all(e and len(stations[s])==1 and stations[s][0][1] and xy(*stations[s][0][2:]) for s,e in seq):continue
            out[seq].add("latest_stage_interval")
    return out

def complete_path(stops):
    return len(stops)>=2 and [p for p,_ in stops]==list(range(1,len(stops)+1))

def read_events(db,lid,start,end):
    conflicts=bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_conflicts'").fetchone())
    extra=" AND NOT EXISTS(SELECT 1 FROM event_conflicts q WHERE q.id=e.id)" if conflicts else ""
    return [(str(v),str(d),str(s),str(k),t) for v,d,s,k,t in db.execute(
        "SELECT vehicle,direction,station,event_type,event_time FROM events e WHERE line_id=? AND event_time>=? AND event_time<?"+extra+" ORDER BY event_time",(lid,start,end))
        if v and d and s and k and t]

def recover(c,stage,events,report,start,end):
    targets={r["segment_id"]:r for r in report["directions"] if not r["flags"]["catalogue_path"]}
    raw,stats=read_rows(c)
    stations=defaultdict(list)
    for sid,oid,name,lat,lon in c.execute("SELECT id,official_id,name,latitude,longitude FROM busx_stations"):
        stations[str(oid)].append((sid,name,lat,lon))
    groups=defaultdict(lambda:defaultdict(set))
    digest=stage.execute("SELECT digest FROM active_snapshots WHERE kind='relations'").fetchone()[0]
    for line,seg,p,e,s in stage.execute("""SELECT official_id,segment_id,position,event_station_id,physical_source_id
            FROM station_observations WHERE digest=?""",(digest,)):
        try:p=int(p)
        except (ValueError,TypeError):continue
        if line and seg and e and s and 1<=p<999:groups[str(line),str(seg)][p].add((str(s),str(e)))
    # Compare every segment on the same parent, including non-displayed siblings.
    siblings=defaultdict(list)
    for sid,seg,line,o,d in c.execute("""SELECT s.id,s.official_id,l.official_id,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id"""):
        siblings[str(line)].append((sid,str(seg),o,d))
    by_line=defaultdict(list)
    for sid,r in targets.items():by_line[str(r["official_line_id"])].append(sid)
    results=[]
    for index,(lid,ids) in enumerate(sorted(by_line.items()),1):
        records=read_events(events,lid,start,end)
        claims=defaultdict(set);found=defaultdict(list);opts_by_sid={}
        # Compute once for each distinct event sequence.
        cache={}
        for sid,seg,o,d in siblings[lid]:
            opts=candidates(raw[lid,seg],o,d,stations)
            for seq,parts in stage_candidates(groups[lid,seg],o,d,stations).items():opts[seq].update(parts)
            opts_by_sid[sid]=opts
            for seq,parts in opts.items():
                dual=tuple(e for _,e in seq)
                if len(set(dual))!=len(dual):continue
                if dual not in cache:cache[dual]=observed_candidates(records,dual)
                js=cache[dual]
                found[sid].append((seq,parts,js))
                for j in js:
                    key=(j["date"],j["vehicle"],j["direction"],tuple(j["evidence"][0]))
                    claims[key].add((sid,seq))
        for sid in ids:
            r=targets[sid];entry={"segment_id":sid,"name":r["name"],"origin":r["origin"],"destination":r["destination"],
                "official_line_id":lid,"official_segment_id":str(r["official_segment_id"]),"candidates":[]}
            supported=[]
            for seq,parts,js in found[sid]:
                unique=[j for j in js if claims[j["date"],j["vehicle"],j["direction"],tuple(j["evidence"][0])]=={(sid,seq)}]
                days=sorted({j["date"] for j in unique});dirs=sorted({j["direction"] for j in unique})
                detail={"physical_ids":[s for s,_ in seq],"event_ids":[e for _,e in seq],"sources":sorted(parts),
                        "full_journey_candidates":len(js),"unshared_journey_candidates":len(unique),"days":days,"direction_codes":dirs}
                entry["candidates"].append(detail)
                if len(days)>=2 and len(dirs)==1:supported.append((seq,detail))
            existing=c.execute("SELECT position,station_id FROM busx_route_stops WHERE segment_id=? ORDER BY position",(sid,)).fetchall()
            if existing:entry["status"]="existing_path_preserved"
            elif not opts_by_sid.get(sid):entry["status"]="no_complete_relation_candidate"
            elif not supported:entry["status"]="no_two_day_unshared_journeys"
            elif len(supported)!=1:entry["status"]="conflicting_observed_paths"
            else:
                seq,detail=supported[0]
                # Require raw physical/event relation evidence AND latest stage
                # agreement. Historical paths alone do not establish freshness.
                if "latest_stage_interval" not in detail["sources"] or len(detail["sources"])<2:
                    entry["status"]="single_source_path_needs_review"
                else:
                    entry["status"]="corroborated_path_candidate"
                    entry["stops"]=[{"position":i,"station_id":stations[s][0][0],"official_station_id":s,"event_station_id":e,
                        "name":stations[s][0][1]} for i,(s,e) in enumerate(seq,1)]
            results.append(entry)
        if index%10==0 or index==len(by_line):print("parent_lines",index,"/",len(by_line),flush=True)
    if {r["segment_id"] for r in results}!=set(targets):raise ValueError("target identity mismatch")
    return results

def self_test():
    stations=defaultdict(list,{"a":[("A","甲",30,120)],"b":[("B","乙",30,120)],"c":[("C","丙",30,120)]})
    g={5:{("a","10")},6:{("b","11")},7:{("c","12")}}
    assert list(stage_candidates(g,"甲","丙",stations))==[(("a","10"),("b","11"),("c","12"))]
    assert not stage_candidates({5:g[5],7:g[7]},"甲","丙",stations)
    rows=[("v","1","10","2","2026-12-04 08:00:00"),("v","1","11","1","2026-12-04 08:02:00"),("v","1","12","1","2026-12-04 08:04:00")]
    assert len(observed_candidates(rows,("10","11","12")))==1
    print("ACTIVE_EVENT_PATH_TEST_OK")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit",type=Path,required=True)
    p.add_argument("--stage",type=Path,required=True)
    p.add_argument("--events",type=Path,default=Path("/opt/busx-core/data/city_events.db"))
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--start",default="2026-12-04")
    p.add_argument("--end",default="2026-12-08")
    a=p.parse_args();self_test()
    if not 1<=(dt.date.fromisoformat(a.end)-dt.date.fromisoformat(a.start)).days<=7:p.error("invalid window")
    if a.output.exists() or a.output.suffix!=".json":p.error("new output required")
    report=json.loads(a.audit.read_text())
    with closing(ro(a.legacy)) as c,closing(ro(a.stage)) as s,closing(ro(a.events)) as e:
        rows=recover(c,s,e,report,a.start,a.end)
    summary={"directions":len(rows),"window":[a.start,a.end],"counts":dict(Counter(r["status"] for r in rows)),"publication":"disabled"}
    with a.output.open("x",encoding="utf-8") as f:json.dump({"summary":summary,"directions":rows},f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print("ACTIVE_EVENT_PATH_RECOVERY_OK",a.output)

if __name__=="__main__":main()
