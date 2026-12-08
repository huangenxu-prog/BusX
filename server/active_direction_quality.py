"""Audit every currently visible direction. Read-only evidence; no provider requests."""
import argparse
import datetime as dt
import json
import math
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from busx_api import operating_metadata, norm

ROOT=Path("/opt/busx-official-plans")
ZONE=ZoneInfo("Asia/Shanghai")

def ro(path):
    c=sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=10)
    c.execute("PRAGMA query_only=ON")
    c.execute("BEGIN")
    return c

def has(c,t):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(t,)).fetchone())

def xy(lat,lon):
    try:return 29<=float(lat)<=31 and 119<=float(lon)<=122
    except (ValueError,TypeError):return False

def clock(s):
    return isinstance(s,str) and bool(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?",s))

def plan_clock(day,value):
    if clock(value):return value
    if not isinstance(value,str):return None
    try:
        t=dt.datetime.fromisoformat(value)
        if t.tzinfo is None and t.date().isoformat()==day:return t.strftime("%H:%M:%S")
    except ValueError:pass
    return None

def plans_for(c,line,seg,origin,destination,sequence):
    rows=list(c.execute("""SELECT id,origin_code,destination_code,origin_name,destination_name,status
        FROM dossiers WHERE line_id=? AND segment_id=?""",(line,seg)))
    result={"archive_status":"missing","dates":{},"candidate_dossiers":[]}
    matches=[]
    for did,o,d,on,dn,status in rows:
        stops=list(c.execute("SELECT position,station_id,name FROM stops WHERE dossier_id=? ORDER BY position",(did,)))
        dates=defaultdict(list)
        invalid=0
        for day,_,t in c.execute("SELECT service_date,ordinal,departure FROM plans WHERE dossier_id=? ORDER BY service_date,ordinal",(did,)):
            v=plan_clock(day,t)
            if v is not None:dates[day].append(v)
            else:invalid+=1
        item={"id":did,"status":status,"origin_code":o,"destination_code":d,"stops":len(stops),
              "plan_dates":len(dates),"plan_records":sum(map(len,dates.values())),"invalid_records":invalid,
              "endpoint_names_match":bool(norm(on)==norm(origin) and norm(dn)==norm(destination)),
              "exact_path_match":bool(sequence and tuple(str(s) for _,s,_ in stops)==sequence),
              "endpoint_codes_match":bool(sequence and str(o)==sequence[0] and str(d)==sequence[-1])}
        result["candidate_dossiers"].append(item)
        if (len(sequence)>=2 and [p for p,_,_ in stops]==list(range(1,len(stops)+1))
            and tuple(str(s) for _,s,_ in stops)==sequence and str(o)==sequence[0] and str(d)==sequence[-1]
            and norm(on)==norm(origin) and norm(dn)==norm(destination) and not invalid):
            matches.append((item,dict(dates)))
    if len(matches)==1:
        item,dates=matches[0]
        result.update(archive_status="identity_and_path_matched" if dates else "matched_no_plan",
                      dates=dates,dossier_id=item["id"],dossier_status=item["status"])
    elif rows:result["archive_status"]="ambiguous_or_path_unverified"
    return result

def archive_path():
    try:
        pid=int(subprocess.check_output(["systemctl","show","busx-fusion-api.service","-p","MainPID","--value"],text=True).strip())
        cmd=Path("/proc/"+str(pid)+"/cmdline").read_bytes().decode().split("\0")
        if "--history-db" in cmd:return Path(cmd[cmd.index("--history-db")+1])
        for arg in cmd:
            if arg.startswith("--history-db="):return Path(arg.split("=",1)[1])
    except (OSError,ValueError,IndexError,subprocess.SubprocessError):pass
    return None

def live_identity(c,sid,seq):
    if not has(c,"busx_source_mapping") or not has(c,"verified_routes"):return None
    rows=c.execute("""SELECT source_id,payload FROM busx_source_mapping WHERE entity_type='segment'
        AND busx_id=? AND source='chelaile' AND status='verified'""",(sid,)).fetchall()
    if len(rows)!=1:return None
    source,raw=rows[0]
    if c.execute("""SELECT count(*) FROM busx_source_mapping WHERE entity_type='segment'
        AND source='chelaile' AND source_id=? AND status='verified'""",(source,)).fetchone()[0]!=1:return None
    record=c.execute("SELECT payload FROM verified_routes WHERE realtime_line_id=? AND status='verified'",(source,)).fetchone()
    if not record:return None
    try:
        d=json.loads(record[0])
        if str(d["line"]["lineId"])!=source:return None
        expected=[(str(x["order"]),str(x["sId"])) for x in d["stations"] if str(x["order"])!="999"]
        if len(expected)<2 or [p for p,_ in expected]!=[str(i) for i in range(1,len(expected)+1)]:return None
        if not raw:return None
        approval=json.loads(raw)
        pos=approval["positions"]
        if approval["scope"]!="vehicle_direction_only":return None
        if expected!=[(str(x["order"]),x["source_station_id"]) for x in pos]:return None
        if seq!=[(x["order"],x["busx_station_id"]) for x in pos]:return None
        return source,expected
    except (ValueError,TypeError,KeyError,AttributeError):return None

def gps_evidence(c,identity,since,until):
    if not identity:return {"status":"mapping_missing","snapshots":0}
    if c is None:return {"status":"archive_unavailable","snapshots":0}
    source,expected=identity
    n=0;last=None;vehicles=set()
    for epoch,raw,payload in c.execute("""SELECT observed_epoch,identity,payload FROM upstream_snapshots
        WHERE kind='position' AND source='chelaile' AND source_line=? AND observed_epoch>=? AND observed_epoch<?""",(source,since,until)):
        try:
            if [tuple(x) for x in json.loads(raw)["ordered_stops"]]!=expected:continue
            p=json.loads(payload)
            if p.get("upstream_real_data") is not True:continue
            valid=[v for v in p["vehicles"] if v.get("bus_id") and xy(v.get("latitude"),v.get("longitude")) and 1<=int(v["order"])<=len(expected)]
            if not valid:continue
            n+=1;last=max(epoch,last or epoch);vehicles.update(str(v["bus_id"]) for v in valid)
        except (ValueError,KeyError,TypeError,AttributeError):continue
    return {"status":"archived_real_gps" if n else "no_verified_gps_archive","snapshots":n,
        "vehicles":len(vehicles),"last_received_at":dt.datetime.fromtimestamp(last,ZONE).isoformat() if last else None}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--roster",type=Path,default=Path("/opt/busx-display-roster/roster.json"))
    p.add_argument("--dossier",type=Path,default=ROOT/"route_dossiers_v13.sqlite3")
    p.add_argument("--estimates",type=Path,default=ROOT/"remote_estimates.json")
    p.add_argument("--operating-audit",type=Path)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--history-db",type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    if a.self_test:
        assert plan_clock("2026-12-05","2026-12-05 06:30:00")=="06:30:00"
        assert plan_clock("2026-12-05","06:30:00")=="06:30:00"
        assert plan_clock("2026-12-05","2026-12-06 06:30:00") is None
        assert plan_clock("2026-12-05","25:30") is None
        print("PLAN_CLOCK_TEST_OK");return
    if not a.output or not a.operating_audit:p.error("audit and output required")
    if a.output.suffix!=".json" or a.output.exists():p.error("new JSON output required")
    roster=json.loads(a.roster.read_text())
    if roster["schema"]!=1:raise ValueError("invalid roster")
    hidden=set(roster["hidden"])
    old=json.loads(a.operating_audit.read_text())
    evidence={r["segment_id"]:r for r in old["all_directions"]}
    est={}
    snapshot_date=None
    if a.estimates.is_file():
        data=json.loads(a.estimates.read_text())
        if data.get("source")=="matched_historical_observations" and data.get("is_realtime") is False:
            snapshot_date=data["service_date"];est={r["id"]:r for r in data["items"]}
    now=dt.datetime.now(ZONE)
    since=dt.datetime.combine(now.date()-dt.timedelta(days=7),dt.time(),ZONE).timestamp()
    history=a.history_db or archive_path()
    gps=None
    if history and history.is_file():
        gps=ro(history)
        if not has(gps,"upstream_snapshots"):gps.close();gps=None
    results=[]
    counts=Counter()
    gaps=Counter()
    try:
        with closing(ro(a.legacy)) as c,closing(ro(a.dossier)) as d:
            retired={r[0] for r in c.execute("SELECT id FROM busx_retired_segments")} if has(c,"busx_retired_segments") else set()
            rows=[r for r in c.execute("""SELECT s.id,s.official_id,l.official_id,l.name,s.start_name,s.end_name
                FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id ORDER BY l.name,s.id""") if r[0] not in hidden|retired]
            if not rows:raise ValueError("empty visible roster")
            for i,(sid,seg,line,name,origin,destination) in enumerate(rows,1):
                stops=list(c.execute("""SELECT r.position,r.station_id,s.official_id,s.name,s.latitude,s.longitude
                    FROM busx_route_stops r LEFT JOIN busx_stations s ON s.id=r.station_id WHERE r.segment_id=? ORDER BY r.position""",(sid,)))
                path_ok=(len(stops)>=2 and [r[0] for r in stops]==list(range(1,len(stops)+1))
                    and all(r[1] and r[2] and r[3] for r in stops) and norm(stops[0][3])==norm(origin) and norm(stops[-1][3])==norm(destination))
                seq=tuple(str(r[2]) for r in stops) if path_ok else ()
                meta=operating_metadata(c,sid)
                plan=plans_for(d,str(line),str(seg),origin,destination,seq)
                identity=live_identity(c,sid,[(r[0],r[1]) for r in stops])
                g=gps_evidence(gps,identity,since,now.timestamp())
                e=est.get(sid,{})
                matched_est=bool(path_ok and e.get("stops") and [(x["position"],x["station_id"]) for x in e["stops"]]==[(r[0],r[1]) for r in stops] and e.get("trips"))
                ev=evidence.get(sid,{})
                current_plan=now.date().isoformat() in plan["dates"]
                flags={"catalogue_path":bool(path_ok),"all_station_coordinates":bool(path_ok and all(xy(r[4],r[5]) for r in stops)),
                    "first_time":meta["first_time"] is not None,"last_time":meta["last_time"] is not None,
                    "fare":meta["fare"] is not None,"matched_archived_plan":bool(plan["dates"]),"today_archived_plan":current_plan,
                    "exclusive_operation_evidence":ev.get("status")=="direction_evidence",
                    "matched_historical_estimate":matched_est,"verified_live_mapping":bool(identity),
                    "archived_real_gps":g["status"]=="archived_real_gps"}
                counts.update(k for k,v in flags.items() if v)
                missing=[k for k,v in flags.items() if not v]
                gaps.update(missing)
                results.append({"segment_id":sid,"official_segment_id":seg,"official_line_id":line,"name":name,
                    "origin":origin,"destination":destination,"flags":flags,"missing":missing,
                    "stops":[dict(zip(("position","station_id","official_station_id","name","latitude","longitude"),r)) for r in stops],
                    "metadata":meta,"plan":plan,"operating_evidence":ev,
                    "estimate":{"snapshot_date":snapshot_date,"source_date":e.get("source_date") if matched_est else None,
                        "observed_trip_patterns":len(e.get("trips",[])) if matched_est else 0},
                    "gps":g})
                if i%100==0:print("audited",i,"/",len(rows),flush=True)
    finally:
        if gps:gps.close()
    if json.loads(a.roster.read_text())!=roster:raise ValueError("roster changed during audit; rerun")
    summary={"directions":len(results),"coverage":{k:{"present":counts[k],"missing":gaps[k]} for k in sorted(set(counts)|set(gaps))},
        "history_archive":str(history) if history else None,"operation_evidence_window":[old["start"],old["end_exclusive"]],
        "estimate_snapshot_date":snapshot_date,"publication":"disabled",
        "notes":["Catalogue sequence completeness is not proof of current route accuracy.",
        "Archived plan matches are not a certified complete timetable; today_archived_plan does not establish full-day coverage.",
        "GPS archive evidence is historical, not a current live availability test. No upstream calls made."]}
    with a.output.open("x",encoding="utf-8") as f:json.dump({"summary":summary,"directions":results},f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print("ACTIVE_DIRECTION_QUALITY_OK",a.output)

if __name__=="__main__":main()
