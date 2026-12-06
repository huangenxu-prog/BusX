"""Keep conflicting event variants out of candidate analysis without overwriting raw data."""
import json
from collections import defaultdict

def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS event_conflicts(
        id TEXT NOT NULL, payload TEXT NOT NULL, event_time TEXT NOT NULL,
        PRIMARY KEY(id,payload))""")

def store_page(db,rows,cutoff):
    """Caller owns transaction; raw page ordering/fingerprint stays unchanged."""
    grouped=defaultdict(set)
    for row in rows:grouped[row[0]].add(row)
    if not grouped:return 0,0
    ids=list(grouped)
    marks=",".join("?" for _ in ids)
    previous={r[0]:r for r in db.execute("SELECT id,line_id,station,event_time,vehicle,direction,event_type FROM events WHERE id IN ("+marks+")",ids)}
    flagged={r[0] for r in db.execute("SELECT DISTINCT id FROM event_conflicts WHERE id IN ("+marks+")",ids)}
    insert=[];conflicts=0
    for ident,variants in grouped.items():
        prior=previous.get(ident)
        if prior is not None:variants.add(prior)
        if ident in flagged or len(variants)>1:
            if any(r[3][:10]>=cutoff for r in variants) or prior is not None or ident in flagged:
                conflicts+=1
                db.executemany("INSERT OR IGNORE INTO event_conflicts VALUES(?,?,?)",
                    [(ident,json.dumps(r,ensure_ascii=False,separators=(",",":")),r[3]) for r in variants])
            continue
        row=next(iter(variants))
        if prior is None and row[3][:10]>=cutoff:insert.append(row)
    db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?)",insert)
    return len(insert),conflicts

def filter_for_analysis(db):
    """Connection-local read-only view, preserves compatibility with legacy DBs."""
    if db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='event_conflicts'").fetchone():
        db.execute("""CREATE TEMP VIEW IF NOT EXISTS events AS
            SELECT e.* FROM main.events e WHERE NOT EXISTS
            (SELECT 1 FROM main.event_conflicts q WHERE q.id=e.id)""")
