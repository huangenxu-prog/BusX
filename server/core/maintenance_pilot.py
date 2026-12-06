"""Independent offline maintenance pilot. Does not collect or delete events."""
import argparse
import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

from analyze import atomic_json
from daily import run
from event_store import seed,window

ZONE=ZoneInfo("Asia/Shanghai")


def retention_preview(db,as_of):
    cutoff,_=window(as_of)
    db=Path(db).resolve(strict=True)
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("BEGIN")
        expired=c.execute("SELECT count(*) FROM events WHERE event_time<?",(cutoff,)).fetchone()[0]
        total=c.execute("SELECT count(*) FROM events").fetchone()[0]
    return {"cutoff_exclusive":cutoff,"expired_rows":expired,"total_rows":total,
            "applied":False,"reason":"coverage not independently validated"}


def pilot(source,root,as_of):
    source=Path(source).resolve(strict=True)
    root=Path(root).resolve()
    if source==root or source in root.parents or root in source.parents:
        raise ValueError("pilot and source directories must be separate")
    root.mkdir(parents=True,exist_ok=False)
    store=root/"data"/"city_events.db"
    result=seed(store,[source/"city_events.db",source/"city_events_backfill.db"],as_of)
    atomic_json(root/"seed.json",result)
    analysis=run(source,root/"analysis",as_of+dt.timedelta(days=1),7,store,True)
    preview=retention_preview(store,as_of)
    observed={row[0] for row in analysis["observed_days"]}
    expected={(as_of-dt.timedelta(days=i)).isoformat() for i in range(1,7)}
    report={"status":"pilot_complete_candidate_only","seed":result,
            "analysis":analysis,"missing_completed_days":sorted(expected-observed),
            "current_day":as_of.isoformat(),"current_day_complete":False,
            "retention":preview,"publication":"disabled"}
    atomic_json(root/"pilot.json",report)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--as-of",type=dt.date.fromisoformat)
    a=p.parse_args()
    print(json.dumps(pilot(a.source,a.root,a.as_of or dt.datetime.now(ZONE).date()),ensure_ascii=False))


if __name__=="__main__":
    main()
