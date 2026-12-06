"""Repeatable offline analysis of locally collected government data.

This is deliberately not a network collector. It never touches the live
gateway or published timetable. Failed runs do not replace the latest report.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import sqlite3
import tempfile
import uuid
from pathlib import Path
from contextlib import closing
from zoneinfo import ZoneInfo
from ingest import open_stage,import_snapshot
from analyze import analyze,atomic_json
from recover_paths import recover

def run(source,root,end,days=7,events_db=None,recovery=False):
    source=Path(source).resolve();root=Path(root).resolve()
    if root==source or source in root.parents or root in source.parents:
        raise ValueError("analysis and source directories must be separate")
    if not 1<=days<=7:raise ValueError("analysis window must be 1-7 days")
    events_db=Path(events_db or source/"city_events.db").resolve(strict=True)
    if root==events_db.parent or root in events_db.parents:
        raise ValueError("analysis output must not contain event store")
    root.mkdir(parents=True,exist_ok=True)
    with (root/"analysis.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run_id=end.isoformat()+"-"+uuid.uuid4().hex
        work=root/run_id
        work.mkdir()
        try:
            with closing(open_stage(work/"stage.db")) as stage:
                imports={}
                for kind,name in (("lines","lines_clean.json"),("relations","relations_clean.json")):
                    imports[kind]=import_snapshot(stage,kind,(source/name).read_bytes())
                with closing(sqlite3.connect(events_db.as_uri()+"?mode=ro",uri=True)) as events:
                    events.execute("BEGIN")
                    report=analyze(stage,events,(end-dt.timedelta(days=days)).isoformat(),end.isoformat())
                    day_counts=list(events.execute("""SELECT substr(event_time,1,10),count(*),count(DISTINCT line_id),
                        min(event_time),max(event_time) FROM events WHERE event_time>=? AND event_time<?
                        GROUP BY 1 ORDER BY 1""",(report["start"],report["end_exclusive"])))
                    recovered=recover(stage,events,report) if recovery and report["observed_event_bounds"][2] else None
                if not report["observed_event_bounds"][2]:
                    raise ValueError("no observed events in requested window")
                atomic_json(work/"analysis.json",report)
                if recovered is not None:atomic_json(work/"recovery.json",recovered)
            summary={"run_id":run_id,"status":"candidate_only","imports":imports,
                "counts":report["counts"],"observed_event_bounds":report["observed_event_bounds"],
                "start":report["start"],"end_exclusive":report["end_exclusive"],
                "event_store":str(events_db),"observed_days":[list(x) for x in day_counts],
                "coverage":"unverified","recovery_counts":recovered["counts"] if recovered is not None else None}
            atomic_json(work/"summary.json",summary)
            atomic_json(root/"latest.json",summary)
            return summary
        except Exception as exc:
            atomic_json(work/"failure.json",{"status":"failed","error_type":type(exc).__name__})
            raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--end",type=dt.date.fromisoformat)
    p.add_argument("--days",type=int,default=7)
    p.add_argument("--events-db",type=Path)
    p.add_argument("--recover",action="store_true")
    a=p.parse_args()
    end=a.end or dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    print(json.dumps(run(a.source,a.root,end,a.days,a.events_db,a.recover),ensure_ascii=False))
if __name__=="__main__":main()
