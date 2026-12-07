"""Candidate-only App target reference adapter. No live calls or publication."""
import argparse
import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from business_http import latest
from segment_bridge import bridge,audit
from yesterday_reference import reference
from multi_day_reference import select_day

ZONE=ZoneInfo("Asia/Shanghai")

def target_index(mapping):
    index={}
    for r in mapping["directions"]:
        if r["status"]!="unique_candidate":continue
        if len(r["matches"])!=1:raise ValueError("nonunique direction")
        m=r["matches"][0];sid=m["segment_id"]
        if sid in index:raise ValueError("nonunique segment")
        index[sid]=(r["direction_id"],{p["position"]:p["station_id"] for p in m["positions"]})
    return index

def target_reference(candidate,index,sid,position,station,now,full_day=False,multi_day=False):
    if now.tzinfo is None:raise ValueError("timezone required")
    now=now.astimezone(ZONE)
    if full_day and position!=1:raise ValueError("origin only")
    out={"segment_id":sid,"position":position,"station_id":station,
         "date":now.date().isoformat(),"source_date":(now.date()-dt.timedelta(days=1)).isoformat(),
         "status":"no_reference","is_realtime":False,"publication":"disabled",
         "coverage":"unverified","event_semantics":"unverified","samples":[],
         "reference_epochs":[],"departure_clocks":[]}
    entry=index.get(sid)
    if not entry or not station or entry[1].get(position)!=station:
        return dict(out,reason="target_not_matched")
    result=(select_day(candidate,entry[0],position,now,full_day) if multi_day else None)
    if result is None:result=reference(candidate,entry[0],position,out["date"])
    for k in ("source_date","reference_method","day_type_match","observed_hour_count"):
        if k in result:out[k]=result[k]
    out["samples"]=[s for s in result["samples"]
                    if full_day or dt.datetime.fromisoformat(s["reference_at"]).replace(tzinfo=ZONE)>=now]
    # Server prepares presentation values; preserve legacy samples.
    stamps=[dt.datetime.fromisoformat(s["reference_at"]).replace(tzinfo=ZONE)
            for s in out["samples"]]
    out["reference_epochs"]=sorted({t.timestamp() for t in stamps})
    if full_day:out["departure_clocks"]=sorted({t.strftime("%H:%M") for t in stamps})
    if out["samples"]:out["status"]="candidate_only"
    else:out["reason"]=result.get("reason","no_remaining_yesterday_times")
    return out

def select(live,historical):
    # Do not put historical times in the live arrivals array or treat them as ETA.
    status=live.get("status")
    if status=="predicted" and live.get("arrivals"):
        return {"mode":"realtime","live":live,"historical_reference":None}
    if status in ("unavailable","not_verified","empty","no_prediction") and historical.get("samples"):
        return {"mode":"historical_candidate","live":live,"historical_reference":historical}
    return {"mode":"pending" if status=="refresh_pending" else "unavailable",
            "live":live,"historical_reference":None}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("business","analysis","legacy"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--date",action="append",default=[])
    p.add_argument("--segment");p.add_argument("--position",type=int);p.add_argument("--station")
    p.add_argument("--now",type=dt.datetime.fromisoformat)
    a=p.parse_args()
    path,pointer=latest(a.business)
    stage=a.analysis/pointer["run_id"]/"stage.db"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as c,closing(sqlite3.connect(a.legacy.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as l,closing(sqlite3.connect(stage.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as s:
        for db in (c,l,s):db.execute("BEGIN")
        m=bridge(c,l,s)
        out={"run_id":pointer["run_id"],"counts":m["counts"],
             "matched_stop_occurrences":m["matched_stop_occurrences"],
             "reference_audits":[audit(c,m,day) for day in a.date],"publication":"disabled"}
        if any(x is not None for x in (a.segment,a.position,a.station)):
            if not a.segment or not a.position or not a.station:p.error("complete target required")
            out["reference"]=target_reference(c,target_index(m),a.segment,a.position,a.station,a.now or dt.datetime.now(ZONE))
    print(json.dumps(out,ensure_ascii=False))
if __name__=="__main__":main()
