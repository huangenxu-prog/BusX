"""Immutable official snapshot import; separate raw and candidate data from publication."""
import argparse,hashlib,json,sqlite3,datetime as dt
from pathlib import Path
from contextlib import closing

SCHEMA="""
CREATE TABLE IF NOT EXISTS snapshots(
 digest TEXT PRIMARY KEY, kind TEXT NOT NULL, imported_at TEXT NOT NULL, row_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS raw_rows(
 digest TEXT NOT NULL REFERENCES snapshots(digest), position INTEGER NOT NULL,
 payload TEXT NOT NULL, PRIMARY KEY(digest,position)
);
CREATE TABLE IF NOT EXISTS route_endpoints(
 digest TEXT NOT NULL REFERENCES snapshots(digest), official_id TEXT NOT NULL,
 label TEXT NOT NULL, origin TEXT NOT NULL,destination TEXT NOT NULL,
 PRIMARY KEY(digest,official_id,label,origin,destination)
);
CREATE TABLE IF NOT EXISTS station_observations(
 digest TEXT NOT NULL REFERENCES snapshots(digest), official_id TEXT NOT NULL,
 event_station_id TEXT NOT NULL, label TEXT NOT NULL, segment_id TEXT NOT NULL,
 position TEXT NOT NULL, physical_source_id TEXT NOT NULL,
 PRIMARY KEY(digest,official_id,event_station_id,label,segment_id,position,physical_source_id)
);
CREATE INDEX IF NOT EXISTS station_lookup ON station_observations(digest,official_id,event_station_id);
CREATE TABLE IF NOT EXISTS candidate_departures(
 digest TEXT NOT NULL REFERENCES snapshots(digest), official_id TEXT NOT NULL,
 origin TEXT NOT NULL,destination TEXT NOT NULL,stamp TEXT NOT NULL,
 PRIMARY KEY(digest,official_id,origin,destination,stamp)
);
CREATE TABLE IF NOT EXISTS active_snapshots(
 kind TEXT PRIMARY KEY,digest TEXT NOT NULL REFERENCES snapshots(digest)
);
"""
def open_stage(path):
    c=sqlite3.connect(path,timeout=30)
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    return c

def value(row,key):
    v=row.get(key)
    return str(v).strip() if v is not None else ""

def import_snapshot(c,kind,raw):
    if kind not in ("lines","relations","candidates"):raise ValueError("unknown snapshot kind")
    rows=json.loads(raw)
    if not isinstance(rows,list) or not rows or not all(isinstance(r,dict) for r in rows):
        raise ValueError("expected nonempty JSON object array")
    digest=hashlib.sha256(kind.encode()+b"\x00"+raw).hexdigest()
    counts={"raw":len(rows),"indexed":0,"rejected":0}
    with c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM snapshots WHERE digest=?",(digest,)).fetchone():
            c.execute("INSERT INTO active_snapshots VALUES(?,?) ON CONFLICT(kind) DO UPDATE SET digest=excluded.digest",(kind,digest))
            return {"digest":digest,"existing":True}
        c.execute("INSERT INTO snapshots VALUES(?,?,?,?)",(digest,kind,dt.datetime.now(dt.timezone.utc).isoformat(),len(rows)))
        for pos,r in enumerate(rows):
            c.execute("INSERT INTO raw_rows VALUES(?,?,?)",(digest,pos,json.dumps(r,ensure_ascii=False)))
            lid=value(r,"line_id")
            if not lid:
                counts["rejected"]+=1;continue
            before=c.total_changes
            if kind=="lines":
                label=value(r,"line_name")
                for k in ("line_up","line_down"):
                    pair=value(r,k).split("-")
                    if label and len(pair)==2 and all(x.strip() for x in pair):
                        c.execute("INSERT OR IGNORE INTO route_endpoints VALUES(?,?,?,?,?)",(digest,lid,label,*[x.strip() for x in pair]))
            elif kind=="relations":
                sid,label=value(r,"station_dual_order"),value(r,"station_name")
                if sid and label:
                    c.execute("INSERT OR IGNORE INTO station_observations VALUES(?,?,?,?,?,?,?)",
                        (digest,lid,sid,label,value(r,"segmentid"),value(r,"station_number"),value(r,"station_id")))
            else:
                o,d=value(r,"origin"),value(r,"destination")
                times=r.get("departures")
                if o and d and isinstance(times,list):
                    for t in times:
                        try:stamp=dt.datetime.fromisoformat(t)
                        except (TypeError,ValueError):continue
                        if stamp.tzinfo is not None:continue
                        c.execute("INSERT OR IGNORE INTO candidate_departures VALUES(?,?,?,?,?)",(digest,lid,o,d,stamp.isoformat(timespec="minutes")))
            counts["indexed"]+=c.total_changes-before
            if c.total_changes==before:counts["rejected"]+=1
        if not counts["indexed"]:raise ValueError("snapshot has no usable records")
        c.execute("INSERT INTO active_snapshots VALUES(?,?) ON CONFLICT(kind) DO UPDATE SET digest=excluded.digest",(kind,digest))
    return {"digest":digest,**counts}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--kind",required=True,choices=["lines","relations","candidates"])
    p.add_argument("--input",required=True,type=Path)
    a=p.parse_args()
    with closing(open_stage(a.db)) as c:
        print(json.dumps(import_snapshot(c,a.kind,a.input.read_bytes()),ensure_ascii=False))
if __name__=="__main__":main()
