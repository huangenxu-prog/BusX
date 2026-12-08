"""Daily remote browsing snapshot. Static catalogue + historical estimates only.
No live requests, no planned departures, no production database changes.
"""
import argparse
import datetime as dt
import json
import math
import os
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from business_http import latest
from segment_bridge import bridge
from app_reference import target_index

ZONE=ZoneInfo("Asia/Shanghai")
MAX_BYTES=12_000_000


def read_only(path):
    return sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True)


import sqlite3


def choose_day(days,target):
    valid=[]
    for day,trips in days.items():
        date=dt.date.fromisoformat(day)
        age=(target-date).days
        if not 1<=age<=7 or not trips:continue
        same=(date.weekday()<5)==(target.weekday()<5)
        hours=len({trip[0]//3600 for trip in trips})
        valid.append(((same,hours,-age),day,trips))
    return max(valid,key=lambda x:x[0]) if valid else None


def observed_trips(c,did,positions,target):
    n=len(positions)
    if n<2:return {}
    begin=(target-dt.timedelta(days=7)).isoformat()
    rows=c.execute("""SELECT j.id,j.sample_date,o.position,o.observed_at,o.event_type
        FROM journeys j JOIN observations o ON o.journey_id=j.id
        WHERE j.direction_id=? AND j.sample_date>=? AND j.sample_date<?
        ORDER BY j.id,o.position""",(did,begin,target.isoformat()))
    groups=defaultdict(list)
    for jid,day,p,stamp,kind in rows:groups[jid].append((day,p,stamp,kind))
    days=defaultdict(set)
    for values in groups.values():
        if len(values)!=n or [v[1] for v in values]!=list(range(1,n+1)):continue
        if [v[3] for v in values]!=["2"]+["1"]*(n-1):continue
        try:
            stamps=[dt.datetime.fromisoformat(v[2]) for v in values]
            day=values[0][0]
            if any(t.tzinfo is not None or t.date().isoformat()!=day or v[0]!=day for t,v in zip(stamps,values)):continue
            seconds=tuple(t.hour*3600+t.minute*60+t.second for t in stamps)
            if not all(a<b for a,b in zip(seconds,seconds[1:])) or seconds[-1]-seconds[0]>14400:continue
            days[day].add(seconds)
        except (ValueError,TypeError):continue
    return {day:sorted(trips) for day,trips in days.items()}


def build(c,legacy,index,target,run):
    retired=set()
    if legacy.execute("SELECT 1 FROM sqlite_master WHERE name='busx_retired_segments'").fetchone():
        retired={r[0] for r in legacy.execute("SELECT id FROM busx_retired_segments")}
    coords=[]
    for lat,lon in legacy.execute("SELECT latitude,longitude FROM busx_stations"):
        if isinstance(lat,(int,float)) and isinstance(lon,(int,float)) and math.isfinite(lat) and math.isfinite(lon) and 29<=lat<=31 and 119<=lon<=122:coords.append((lat,lon))
    if not coords:raise ValueError("no valid service coordinates")
    bounds={"south":min(x[0] for x in coords),"north":max(x[0] for x in coords),
            "west":min(x[1] for x in coords),"east":max(x[1] for x in coords)}
    stops=defaultdict(list)
    for sid,p,station,name in legacy.execute("""SELECT r.segment_id,r.position,r.station_id,s.name
        FROM busx_route_stops r JOIN busx_stations s ON s.id=r.station_id ORDER BY r.segment_id,r.position"""):
        stops[sid].append({"position":p,"station_id":station,"name":name})
    items=[]
    for sid,lid,name,origin,destination in legacy.execute("""SELECT s.id,l.id,l.name,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id ORDER BY l.name,s.id"""):
        if sid in retired:continue
        if not all(isinstance(x,str) and x for x in (sid,lid,name)):continue
        stations=stops[sid]
        if [s["position"] for s in stations]!=list(range(1,len(stations)+1)):
            stations=[]
        item={"id":sid,"line_id":lid,"name":name,"origin":origin or "待确认","destination":destination or "待确认",
              "stops":stations,"source_date":None,"day_type_match":None,"trips":[]}
        entry=index.get(sid)
        if entry and len(stations)>=2 and entry[1]=={s["position"]:s["station_id"] for s in stations}:
            chosen=choose_day(observed_trips(c,entry[0],entry[1],target),target)
            if chosen:
                rank,day,trips=chosen
                item.update(source_date=day,day_type_match=rank[0],trips=trips)
        items.append(item)
    if not items:raise ValueError("empty catalogue")
    return {"schema":1,"service_date":target.isoformat(),"timezone":"Asia/Shanghai",
            "source":"matched_historical_observations","is_realtime":False,"run_id":run,
            "coverage":"unverified","bounds":bounds,"items":items}


def generate(business,analysis,legacy,target,output):
    path,pointer=latest(business)
    stage=Path(analysis)/pointer["run_id"]/"stage.db"
    with closing(read_only(path)) as c,closing(read_only(legacy)) as l,closing(read_only(stage)) as s:
        for db in (c,l,s):db.execute("BEGIN")
        index=target_index(bridge(c,l,s))
        result=build(c,l,index,target,pointer["run_id"])
    raw=json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    if len(raw)>MAX_BYTES:raise ValueError("snapshot exceeds size limit")
    output=Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent,prefix=".estimate-",delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(raw);f.flush();os.fsync(f.fileno())
            os.replace(tmp,output)
        finally:tmp.unlink(missing_ok=True)
    print(json.dumps({"service_date":result["service_date"],"directions":len(result["items"]),
        "with_estimates":sum(bool(x["trips"]) for x in result["items"]),
        "observed_trip_patterns":sum(len(x["trips"]) for x in result["items"]),
        "bytes":len(raw),"output":str(output)},ensure_ascii=False))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("business","analysis","legacy","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--date",type=dt.date.fromisoformat)
    a=p.parse_args()
    if a.output.resolve()==a.legacy.resolve() or a.output.suffix!=".json":p.error("separate JSON output required")
    generate(a.business,a.analysis,a.legacy,a.date or dt.datetime.now(ZONE).date(),a.output)


if __name__=="__main__":main()
