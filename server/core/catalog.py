"""Source-independent catalogue and published departure storage.
No network access. Source identifiers remain opaque strings.
"""
import sqlite3
import uuid
import datetime as dt
import re
import json
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS routes (
 id TEXT PRIMARY KEY, label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS platforms (
 id TEXT PRIMARY KEY, label TEXT NOT NULL, latitude REAL, longitude REAL,
 CHECK(latitude IS NULL OR latitude BETWEEN -90 AND 90),
 CHECK(longitude IS NULL OR longitude BETWEEN -180 AND 180)
);
CREATE TABLE IF NOT EXISTS directions (
 id TEXT PRIMARY KEY, route_id TEXT NOT NULL REFERENCES routes(id),
 origin TEXT NOT NULL, destination TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS direction_stops (
 direction_id TEXT NOT NULL REFERENCES directions(id),
 position INTEGER NOT NULL CHECK(position > 0),
 platform_id TEXT NOT NULL REFERENCES platforms(id),
 PRIMARY KEY(direction_id,position)
);
CREATE TABLE IF NOT EXISTS direction_sources (
 source TEXT NOT NULL, source_id TEXT NOT NULL,
 direction_id TEXT NOT NULL REFERENCES directions(id),
 evidence TEXT NOT NULL, PRIMARY KEY(source,source_id)
);
CREATE TABLE IF NOT EXISTS platform_sources (
 source TEXT NOT NULL, source_id TEXT NOT NULL,
 platform_id TEXT NOT NULL REFERENCES platforms(id),
 evidence TEXT NOT NULL, PRIMARY KEY(source,source_id)
);
CREATE TABLE IF NOT EXISTS departure_samples (
 direction_id TEXT NOT NULL REFERENCES directions(id),
 sample_date TEXT NOT NULL, departure TEXT NOT NULL,
 evidence TEXT NOT NULL, PRIMARY KEY(direction_id,sample_date,departure)
);
CREATE TABLE IF NOT EXISTS publication (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 revision TEXT NOT NULL, published_at TEXT NOT NULL
);
"""

def connect(path):
    c = sqlite3.connect(path, timeout=30)
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    return c

def new_id():
    return uuid.uuid4().hex

def bind_direction(c, source, source_id, direction_id, evidence):
    if not all(isinstance(v,str) and v.strip() for v in (source,source_id,direction_id)):
        raise ValueError("invalid identity")
    existing=c.execute("SELECT direction_id FROM direction_sources WHERE source=? AND source_id=?",
                       (source,source_id)).fetchone()
    if existing and existing[0]!=direction_id:
        raise ValueError("source identity conflict")
    c.execute("INSERT OR IGNORE INTO direction_sources VALUES(?,?,?,?)",
              (source,source_id,direction_id,json.dumps(evidence,ensure_ascii=False,sort_keys=True)))

def publish_samples(c,direction_id,day,times,evidence):
    if dt.date.fromisoformat(day).isoformat()!=day:
        raise ValueError("invalid sample date")
    times=sorted(set(times))
    if not times or any(not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",t) for t in times):
        raise ValueError("invalid departure sample")
    if not evidence:
        raise ValueError("missing provenance")
    payload=json.dumps(evidence,ensure_ascii=False,sort_keys=True)
    c.execute("DELETE FROM departure_samples WHERE direction_id=? AND sample_date=?",(direction_id,day))
    c.executemany("INSERT INTO departure_samples VALUES(?,?,?,?)",
                  [(direction_id,day,t,payload) for t in times])

def read_reference(c,source,source_id,day):
    requested=dt.date.fromisoformat(day)
    row=c.execute("""SELECT d.id,r.label,d.origin,d.destination
        FROM direction_sources s JOIN directions d ON d.id=s.direction_id
        JOIN routes r ON r.id=d.route_id WHERE s.source=? AND s.source_id=?""",
        (source,source_id)).fetchone()
    if not row:return None
    did,name,origin,destination=row
    groups={}
    for date,t in c.execute("""SELECT sample_date,departure FROM departure_samples
        WHERE direction_id=? AND sample_date>=? AND sample_date<? ORDER BY departure""",
        (did,(requested-dt.timedelta(days=14)).isoformat(),day)):
        groups.setdefault(date,[]).append(t)
    if not groups:return None
    def kind(s):return "weekend" if dt.date.fromisoformat(s).weekday()>=5 else "weekday"
    sample=max([d for d in groups if kind(d)==kind(day)] or list(groups))
    return dict(line_id=source_id,name=name,origin=origin,destination=destination,
        service_date=day,day_type=kind(sample),sample_dates=[sample],
        departures=groups[sample],source="shaoxing_observed_departures")
