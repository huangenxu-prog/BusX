"""Read-only historical-data refresh decision; existing analysis unit owns writes."""
import argparse
import datetime as dt
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from event_conflicts import filter_for_analysis

def decision(current, previous, today, yesterday_threshold=1000, older_threshold=10000):
    if min(yesterday_threshold,older_threshold)<1:
        raise ValueError("threshold must be positive")
    yesterday=(today-dt.timedelta(days=1)).isoformat()
    start=(today-dt.timedelta(days=6)).isoformat()
    dates={d for d in set(current)|set(previous) if start<=d<=yesterday}
    deltas={d:current.get(d,0)-previous.get(d,0) for d in sorted(dates)}
    recent=abs(deltas.get(yesterday,0))
    older=sum(abs(v) for d,v in deltas.items() if d!=yesterday)
    return {"refresh":recent>=yesterday_threshold or older>=older_threshold,
            "yesterday":yesterday,"yesterday_delta":deltas.get(yesterday,0),
            "older_absolute_delta":older,"day_deltas":deltas,
            "coverage":"unverified","publication":"disabled"}

def inspect(db, maintenance, business, today):
    start=(today-dt.timedelta(days=6)).isoformat()
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=30)) as c:
        c.execute("BEGIN")
        filter_for_analysis(c)
        current=dict(c.execute("""SELECT substr(event_time,1,10),count(*) FROM events
            WHERE event_time>=? AND event_time<? GROUP BY 1""",(start,today.isoformat())))
    if not current:
        return {"refresh":False,"reason":"no_historical_events","coverage":"unverified"}
    if not maintenance.exists() or not business.exists():
        return {"refresh":True,"reason":"missing_snapshot_metadata","coverage":"unverified"}
    m=json.loads(maintenance.read_text())
    b=json.loads(business.read_text())
    a=m["analysis"]
    if a["run_id"]!=b["run_id"]:
        return {"refresh":True,"reason":"snapshot_run_mismatch","coverage":"unverified"}
    previous={d[0]:d[1] for d in a["observed_days"]}
    return decision(current,previous,today)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--maintenance",type=Path,required=True)
    p.add_argument("--business",type=Path,required=True)
    p.add_argument("--trigger",action="store_true")
    a=p.parse_args()
    today=dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    out=inspect(a.db,a.maintenance,a.business,today)
    print(json.dumps(out,ensure_ascii=False),flush=True)
    if out["refresh"] and a.trigger:
        subprocess.run(["/usr/bin/systemctl","start","--no-block","busx-core-analysis.service"],check=True)
        print("analysis_start_requested",flush=True)

if __name__=="__main__":main()
