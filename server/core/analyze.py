"""Offline analysis of existing city_events.db. Never writes to source databases."""
import argparse
import datetime as dt
import json
import os
import sqlite3
import tempfile
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from paths import paths
from journeys import observed_candidates
from event_conflicts import filter_for_analysis

def analyze(stage,events,start,end):
    filter_for_analysis(events)
    if start>=end:raise ValueError("invalid date range")
    snap=stage.execute("SELECT digest FROM active_snapshots WHERE kind='lines'").fetchone()
    if not snap:raise ValueError("missing lines snapshot")
    relation=stage.execute("SELECT digest FROM active_snapshots WHERE kind='relations'").fetchone()
    if not relation:raise ValueError("missing relations snapshot")
    required={"line_id","vehicle","direction","station","event_type","event_time"}
    if not required.issubset({r[1] for r in events.execute("PRAGMA table_info(events)")}):
        raise ValueError("unexpected events schema")
    routes=defaultdict(set)
    for lid,o,d in stage.execute("SELECT official_id,origin,destination FROM route_endpoints WHERE digest=?",snap):
        routes[lid].add((o,d))
    counts=Counter()
    results=[]
    bounds=events.execute("SELECT min(event_time),max(event_time),count(*) FROM events WHERE event_time>=? AND event_time<?",(start,end)).fetchone()
    for lid,pairs in sorted(routes.items()):
        records=[tuple(str(v) if v is not None else "" for v in row) for row in events.execute(
            """SELECT vehicle,direction,station,event_type,event_time FROM events
               WHERE line_id=? AND event_time>=? AND event_time<? ORDER BY event_time""",(lid,start,end))]
        candidates=[]
        for o,d in sorted(pairs):
            row={"official_id":lid,"origin":o,"destination":d,"status":"no_events","journeys":[]}
            if records:
                options=paths(stage,lid,o,d)
                sequences={tuple(s["event_station_id"] for s in p["stops"]) for p in options}
                if not sequences:row["status"]="missing_path"
                elif len(sequences)>1:row["status"]="ambiguous_path"
                else:
                    sequence=next(iter(sequences))
                    if len(sequence)!=len(set(sequence)):row["status"]="repeated_stop"
                    else:
                        row["journeys"]=observed_candidates(records,sequence)
                        row["status"]="candidate" if row["journeys"] else "no_complete_journey"
                        row["segments"]=[p["segment_id"] for p in options]
            candidates.append(row)
        # Same observed origin departure attributed to multiple distinct endpoints
        # is ambiguous, even if one sequence is a prefix of another.
        claims=defaultdict(set)
        for i,row in enumerate(candidates):
            for j in row["journeys"]:
                claims[(j["vehicle"],j["direction"],tuple(j["evidence"][0]))].add(i)
        for i,row in enumerate(candidates):
            before=len(row["journeys"])
            row["journeys"]=[j for j in row["journeys"] if len(claims[(j["vehicle"],j["direction"],tuple(j["evidence"][0]))])==1]
            row["ambiguous_removed"]=before-len(row["journeys"])
            if before and not row["journeys"]:row["status"]="ambiguous_journey"
            counts[row["status"]]+=1
            counts["candidate_journeys"]+=len(row["journeys"])
            results.append(row)
    return {"schema":1,"status":"candidate_only","start":start,"end_exclusive":end,
        "line_snapshot":snap[0],"relation_snapshot":relation[0],
        "observed_event_bounds":list(bounds),"counts":dict(counts),"directions":results}

def atomic_json(path,data):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix=path.name+".",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage",type=Path,required=True)
    p.add_argument("--events",type=Path,required=True)
    p.add_argument("--start",type=dt.date.fromisoformat,required=True)
    p.add_argument("--end",type=dt.date.fromisoformat,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.resolve() in (a.stage.resolve(),a.events.resolve()):p.error("output must not overwrite source")
    with closing(sqlite3.connect(a.stage.resolve().as_uri()+"?mode=ro",uri=True)) as stage, closing(sqlite3.connect(a.events.resolve().as_uri()+"?mode=ro",uri=True)) as events:
        stage.execute("BEGIN");events.execute("BEGIN")
        report=analyze(stage,events,a.start.isoformat(),a.end.isoformat())
        atomic_json(a.output,report)
        print(json.dumps({"counts":report["counts"],"observed_event_bounds":report["observed_event_bounds"]},ensure_ascii=False))
if __name__=="__main__":main()
