"""Seed an independent event store from legacy SQLite sources, without writing them.

The destination is the new collector's database. Seed is idempotent and
transactional; conflicting payloads for the same ID abort rather than overwrite.
Only the requested date window is imported. Never delete legacy data here.
"""
import argparse
import datetime as dt
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

from collect_events import connect

FIELDS = "id,line_id,station,event_time,vehicle,direction,event_type"
ZONE = ZoneInfo("Asia/Shanghai")


def window(as_of):
    return (as_of-dt.timedelta(days=6)).isoformat(), (as_of+dt.timedelta(days=1)).isoformat()


def seed(destination, sources, as_of):
    destination = Path(destination).resolve()
    sources = [Path(s).resolve(strict=True) for s in sources]
    if not sources or len(set(sources)) != len(sources):
        raise ValueError("distinct source databases required")
    if destination in sources or any(destination.parent == s.parent for s in sources):
        raise ValueError("destination must be in a separate directory")
    if destination.exists() and any(destination.samefile(s) for s in sources):
        raise ValueError("destination aliases source")
    start,end = window(as_of)
    destination.parent.mkdir(parents=True,exist_ok=True)
    summaries = []
    with closing(connect(destination)) as dst:
        with dst:
            dst.execute("BEGIN IMMEDIATE")
            for source in sources:
                read = 0
                with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as src:
                    src.execute("BEGIN")
                    fields = {r[1] for r in src.execute("PRAGMA table_info(events)")}
                    if not set(FIELDS.split(",")).issubset(fields):
                        raise ValueError("unexpected source schema")
                    cur = src.execute("SELECT "+FIELDS+" FROM events WHERE event_time>=? AND event_time<?",(start,end))
                    while True:
                        batch = cur.fetchmany(2000)
                        if not batch:
                            break
                        for row in batch:
                            if not isinstance(row[0],str) or not row[0].strip() or not row[1]:
                                raise ValueError("invalid source event identity")
                            stamp = dt.datetime.fromisoformat(row[3])
                            if stamp.tzinfo is not None or stamp.isoformat(sep=" ") != row[3]:
                                raise ValueError("source timestamp format requires review")
                        dst.executemany("INSERT OR IGNORE INTO events ("+FIELDS+") VALUES(?,?,?,?,?,?,?)",batch)
                        # Check repeated IDs without accepting inconsistent payloads.
                        dst.execute("CREATE TEMP TABLE IF NOT EXISTS incoming ("+FIELDS.replace(",", " TEXT,")+" TEXT)")
                        dst.execute("DELETE FROM incoming")
                        dst.executemany("INSERT INTO incoming VALUES(?,?,?,?,?,?,?)",batch)
                        if dst.execute("""SELECT 1 FROM incoming i JOIN events e ON e.id=i.id
                           WHERE i.line_id IS NOT e.line_id OR i.station IS NOT e.station
                           OR i.event_time IS NOT e.event_time OR i.vehicle IS NOT e.vehicle
                           OR i.direction IS NOT e.direction OR i.event_type IS NOT e.event_type
                           LIMIT 1""").fetchone():
                            raise ValueError("conflicting payload for existing event ID")
                        read += len(batch)
                summaries.append({"source":str(source),"read":read})
            counts = list(dst.execute("""SELECT substr(event_time,1,10),count(*),count(DISTINCT line_id),
                  min(event_time),max(event_time) FROM events GROUP BY 1 ORDER BY 1"""))
    return {"status":"seeded","start":start,"end_exclusive":end,"sources":summaries,"days":counts}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--from-db",type=Path,action="append",required=True)
    p.add_argument("--as-of",type=dt.date.fromisoformat)
    a=p.parse_args()
    print(json.dumps(seed(a.db,a.from_db,a.as_of or dt.datetime.now(ZONE).date()),ensure_ascii=False))


if __name__=="__main__":
    main()
