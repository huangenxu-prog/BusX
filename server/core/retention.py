"""Seven-calendar-day retention for the managed event store only.

Age-based retention is not a claim of source completeness. An unfinished
older sweep defers deletion so the collector can finish its checkpoint.
Default is preview. No legacy or published data is touched.
"""
import argparse
import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from collect_events import load
from event_store import window

def prune(c,as_of,apply=False):
    cutoff,_=window(as_of)
    with c:
        c.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        active=load(c,"active")
        prior=load(c,"last_sweep")
        expired=c.execute("SELECT count(*) FROM events WHERE event_time<?",(cutoff,)).fetchone()[0]
        reason=None
        if active and active["cutoff"]<cutoff:
            reason="older_sweep_active"
        elif not prior and not active:
            reason="collector_state_missing"
        deleted_conflict_variants=0
        if apply and not reason:
            deleted=c.execute("DELETE FROM events WHERE event_time<?",(cutoff,)).rowcount
            if c.execute("SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=\'event_conflicts\'").fetchone():
                deleted_conflict_variants=c.execute("""DELETE FROM event_conflicts WHERE id IN (
                    SELECT q.id FROM event_conflicts q GROUP BY q.id HAVING max(q.event_time)<?
                    ) AND NOT EXISTS (SELECT 1 FROM events e WHERE e.id=event_conflicts.id)""",(cutoff,)).rowcount
        else:deleted=0
        return {"cutoff_exclusive":cutoff,"expired_rows":expired,"deleted_rows":deleted,
                "applied":bool(apply and not reason),"deferred_reason":reason,
                "deleted_conflict_variants":deleted_conflict_variants,
                "coverage":"unverified"}

def managed(path,as_of,apply=False):
    path=Path(path).resolve(strict=True)
    if apply and path!=Path("/opt/busx-core/data/city_events.db"):
        raise ValueError("apply allowed only for the managed event store")
    mode="rw" if apply else "ro"
    with closing(sqlite3.connect(path.as_uri()+"?mode="+mode,uri=True,timeout=30)) as c:
        return prune(c,as_of,apply)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    today=dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    print(json.dumps(managed(a.db,today,a.apply),ensure_ascii=False))
if __name__=="__main__":main()
