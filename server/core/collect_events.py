"""Offline-compatible government event collector with transactional checkpoints.

Uses the existing server sync.py adapter, never changes live services. An
observed sweep is not proof of complete government history. No data deletion.
"""
import argparse
import ast
import datetime as dt
import fcntl
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from zoneinfo import ZoneInfo
from event_conflicts import ensure,store_page

API = "biz06003059iot07c1005evtrealtimebusarrivaldeparturefy"
ZONE = ZoneInfo("Asia/Shanghai")
SIZE = 100


def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS events (
      id TEXT PRIMARY KEY, line_id TEXT, station TEXT, event_time TEXT,
      vehicle TEXT, direction TEXT, event_type TEXT);
    CREATE INDEX IF NOT EXISTS idx_line_time ON events(line_id,event_time);
    CREATE INDEX IF NOT EXISTS idx_event_time ON events(event_time);
    CREATE TABLE IF NOT EXISTS collector_state (
      key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    return db


def load(db, key):
    row = db.execute("SELECT value FROM collector_state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def save(db, key, value):
    db.execute("INSERT INTO collector_state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, json.dumps(value, ensure_ascii=False)))


def field(row, key):
    value = row.get(key)
    return str(value).strip() if value is not None else ""


def parse(rows):
    if not isinstance(rows, list) or len(rows) > SIZE:
        raise ValueError("unexpected page shape")
    parsed = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid event record")
        stamp = field(row, "leave_stationtime")
        t = dt.datetime.fromisoformat(stamp)
        if t.tzinfo is not None:
            t = t.astimezone(ZONE).replace(tzinfo=None)
        if not field(row, "rokey") or not field(row, "line_id"):
            raise ValueError("missing event identity")
        parsed.append((field(row,"rokey"),field(row,"line_id"),field(row,"station_id"),
                       t.isoformat(sep=" "),field(row,"unique_vehicle"),
                       field(row,"up_downgoing"),field(row,"leave_uniquelogo")))
    if any(a[3] < b[3] for a,b in zip(parsed, parsed[1:])):
        raise ValueError("unexpected page ordering")
    return parsed


def fingerprint(rows):
    # Include all stored fields; a change invalidates the resume anchor.
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()


def sweep(db, fetch, cutoff, *, delay=5, sleep=time.sleep, max_pages=None):
    cutoff = dt.date.fromisoformat(cutoff).isoformat()
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be positive")

    with db:ensure(db)

    def get(page):
        rows = parse(fetch(page))
        sleep(delay)
        return rows

    head = get(1)
    if not head:
        raise RuntimeError("empty first page; no confirmed sweep")
    head_hash = fingerprint(head)
    head_ids = [r[0] for r in head]
    state = load(db, "active")
    prior = load(db, "last_sweep")
    # Only an earlier completed date-boundary sweep covering this cutoff
    # can authorize a shorter incremental scan.
    prior_usable = bool(prior and prior["cutoff"] <= cutoff and not prior.get("boundary_anomalies"))
    prior_ids = set(prior["head_ids"]) if prior_usable else set()
    if prior_usable and prior["head_hash"] == head_hash and not state:
        return {"status":"unchanged_head", "inserted":0,
                "note":"head unchanged; not a completeness claim"}

    valid = bool(state and state["cutoff"] == cutoff and state["head_hash"] == head_hash)
    if valid and state["page"] > 0:
        boundary = head if state["page"] == 1 else get(state["page"])
        valid = fingerprint(boundary) == state["last_hash"]
    if not valid:
        state = {"cutoff":cutoff, "head_hash":head_hash, "head_ids":head_ids,
                 "page":0, "last_hash":None, "last_oldest":None,
                 "older":0, "prior_seen":[], "overlap":0, "boundary_anomalies":0}
        with db:
            save(db,"active",state)

    state.setdefault("boundary_anomalies",0)
    if state["boundary_anomalies"]:
        prior_ids=set()
    inserted = 0
    pages = 0
    while max_pages is None or pages < max_pages:
        page = state["page"] + 1
        if page > 1 and page % 100 == 0 and fingerprint(get(1)) != head_hash:
            raise RuntimeError("source head changed; next run revalidates")
        rows = head if page == 1 else get(page)
        if not rows:
            # Empty deep page may be an API limit, not evidence of coverage.
            raise RuntimeError("empty page before verified stopping boundary")
        if state["last_oldest"] and rows[0][3] > state["last_oldest"]:
            # Retry this page, not the entire sweep. Preserve raw order and hash.
            previous_oldest=state["last_oldest"]
            print("page",page,"boundary_overlap_retry","previous_oldest",previous_oldest,
                  "newest",rows[0][3],"oldest",rows[-1][3],flush=True)
            with db:
                added,conflicts=store_page(db,rows,cutoff)
                inserted+=added
            rows=get(page)
            if not rows:
                raise RuntimeError("empty boundary retry; checkpoint retained")
            if rows[0][3]>previous_oldest:
                if rows[-1][3]>previous_oldest:
                    with db:
                        added,conflicts=store_page(db,rows,cutoff)
                        inserted+=added
                    print("page",page,"boundary_reversed","previous_oldest",previous_oldest,
                          "newest",rows[0][3],"oldest",rows[-1][3],flush=True)
                    raise RuntimeError("page boundary reversed after retry; checkpoint retained")
                # A persistent overlap can still contain older records. Save them
                # but do not authorize a future incremental short-cut.
                print("page",page,"boundary_overlap_accepted","previous_oldest",previous_oldest,
                      "newest",rows[0][3],"oldest",rows[-1][3],flush=True)
            # Even if retry resolves it, source instability was observed.
            state["boundary_anomalies"]+=1
            state["overlap"]=0
            state["older"]=0
            prior_ids=set()
        old = state["older"] + 1 if rows[0][3][:10] < cutoff else 0
        seen = set(state["prior_seen"]) | (prior_ids & {r[0] for r in rows})
        # After the entire previous head is found, scan five extra pages.
        overlap = state["overlap"] + 1 if prior_ids and prior_ids <= set(state["prior_seen"]) else 0
        state.update(page=page,last_hash=fingerprint(rows),last_oldest=rows[-1][3],
                     older=old,prior_seen=sorted(seen),overlap=overlap)
        with db:
            added,conflicts=store_page(db,rows,cutoff)
            inserted += added
            save(db,"active",state)
        if conflicts or len({r[0] for r in rows})!=len(rows):
            print("page",page,"duplicate_rows",len(rows)-len({r[0] for r in rows}),"conflicting_ids",conflicts,flush=True)
        pages += 1
        if page == 1 or page % 10 == 0:
            print("page",page,"oldest",rows[-1][3],"inserted",inserted,flush=True)
        if old >= 5 or overlap >= 5:
            if fingerprint(get(1)) != head_hash:
                raise RuntimeError("source head changed at finish; revalidation required")
            reason = "date_boundary" if old >= 5 else "prior_head_overlap"
            result = {"status":"sweep_observed","reason":reason,"page":page,
                      "inserted":inserted,"cutoff":cutoff,"head_hash":head_hash,
                      "boundary_anomalies":state["boundary_anomalies"],"coverage":"unverified",
                      "head_ids":head_ids,"head_time":head[0][3],
                      "completed_at":dt.datetime.now(ZONE).isoformat()}
            with db:
                save(db,"last_sweep",result)
                db.execute("DELETE FROM collector_state WHERE key='active'")
            return result
    return {"status":"checkpointed","page":state["page"],"inserted":inserted,
            "boundary_anomalies":state["boundary_anomalies"]}


def adapter(source):
    tree = ast.parse((source/"sync.py").read_text())
    tree.body = [n for n in tree.body if isinstance(n,(
        ast.Import,ast.ImportFrom,ast.Assign,ast.AnnAssign,ast.FunctionDef))]
    ns = {"__name__":"collector","__file__":str(source/"sync.py")}
    exec(compile(tree,str(source/"sync.py"),"exec"),ns)

    def fetch(page):
        for attempt in range(3):
            try:
                return ns["call"](API,{"pageNum":str(page),"pageSize":str(SIZE)})
            except Exception as exc:
                # Do not log exception payloads: may contain credentials.
                print("retry",page,"attempt",attempt+1,type(exc).__name__,flush=True)
                if attempt < 2:
                    time.sleep(30 * (2 ** attempt))
        raise RuntimeError("upstream request failed after retries")
    return fetch


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--not-before",type=dt.date.fromisoformat,required=True)
    p.add_argument("--delay",type=float,default=5)
    p.add_argument("--max-pages",type=int)
    a=p.parse_args()
    source=a.source.resolve(); dest=a.db.resolve()
    if dest == source or source in dest.parents:
        p.error("collector database must be outside the source directory")
    if a.delay < 3:
        p.error("delay must be at least 3 seconds until upstream limits are verified")
    cutoff=max(a.not_before,dt.datetime.now(ZONE).date()-dt.timedelta(days=6))
    if cutoff > dt.datetime.now(ZONE).date():
        p.error("future cutoff")
    dest.parent.mkdir(parents=True,exist_ok=True)
    os.chdir(source)
    with (source/"collect_city.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=connect(dest)
        try:
            # Finish a long-running sweep across midnight instead of resetting it.
            active = load(db, "active")
            if active:
                previous = dt.date.fromisoformat(active["cutoff"])
                if a.not_before <= previous <= cutoff:
                    cutoff = previous
            print(json.dumps(sweep(db,adapter(source),cutoff.isoformat(),
                                   delay=a.delay,max_pages=a.max_pages),ensure_ascii=False))
        finally:
            db.close()


if __name__ == "__main__":
    main()
