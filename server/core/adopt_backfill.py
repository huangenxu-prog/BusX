"""Adopt a legacy backfill checkpoint after the old collector has released its lock.

This is an explicitly approximate migration of page progress, not proof of
historical completeness. The old sources are never modified.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
from contextlib import closing
from pathlib import Path

from collect_events import adapter, connect, fingerprint, load, parse, save
from event_store import seed


def adopt(db,fetch,page,cutoff,delay=5,sleep=None):
    import time
    sleep=sleep or time.sleep
    cutoff=dt.date.fromisoformat(cutoff).isoformat()
    if page<1:
        raise ValueError("invalid legacy checkpoint")
    if load(db,"active") or load(db,"last_sweep"):
        raise ValueError("collector state already exists; do not replace")
    # Check head, intermediate anchors and last committed page against the
    # imported events. The next sweep rechecks the last logged page before advancing.
    anchors=sorted({1,max(1,page//4),max(1,page//2),max(1,3*page//4),page})
    verified={}
    previous=None
    for n in anchors:
        rows=parse(fetch(n))
        sleep(delay)
        if len(rows)!=100 or len({r[0] for r in rows})!=100 or any(row[3][:10]<cutoff for row in rows):
            raise ValueError("anchor outside expected legacy backfill")
        if previous and rows[0][3]>previous:
            raise ValueError("anchor order changed")
        for row in rows:
            saved=db.execute("SELECT id,line_id,station,event_time,vehicle,direction,event_type FROM events WHERE id=?",(row[0],)).fetchone()
            if saved!=row:
                raise ValueError("legacy anchor mismatch at page "+str(n))
        verified[n]=rows
        previous=rows[-1][3]
    head=verified[1]
    if fingerprint(parse(fetch(1)))!=fingerprint(head):
        raise ValueError("head changed during adoption")
    sleep(delay)
    last=verified[page]
    state={"cutoff":cutoff,"head_hash":fingerprint(head),
           "head_ids":[row[0] for row in head],"page":page,
           "last_hash":fingerprint(last),"last_oldest":last[-1][3],
           "older":0,"prior_seen":[],"overlap":0}
    with db:
        save(db,"active",state)
        save(db,"legacy_adoption",{"page":page,"anchors":anchors,
                                   "coverage":"unverified"})
    return {"status":"checkpoint_adopted","page":page,"anchors":anchors,
            "coverage":"unverified"}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--page",type=int,required=True)
    p.add_argument("--cutoff",default="2026-12-05")
    p.add_argument("--as-of",type=dt.date.fromisoformat,required=True)
    a=p.parse_args()
    source=a.source.resolve(strict=True)
    dest=a.db.resolve()
    if source==dest or source in dest.parents:
        p.error("destination must be independent")
    os.chdir(source)
    with (source/"collect_city.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        seeded=seed(dest,[source/"city_events.db",source/"city_events_backfill.db"],a.as_of)
        with closing(connect(dest)) as db:
            result=adopt(db,adapter(source),a.page,a.cutoff)
    print(json.dumps({"seed":seeded,"adoption":result},ensure_ascii=False))


if __name__=="__main__":
    main()
