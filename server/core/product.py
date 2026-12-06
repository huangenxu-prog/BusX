"""Minimal product-facing static catalogue. No real-time requests or storage."""
import datetime as dt
import re
import json

SCHEMA="""
CREATE TABLE IF NOT EXISTS direction_service (
 direction_id TEXT PRIMARY KEY REFERENCES directions(id),
 first_departure TEXT, last_departure TEXT, fare TEXT,
 source TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_targets (
 source TEXT NOT NULL, source_id TEXT NOT NULL,
 label TEXT NOT NULL, origin TEXT NOT NULL, destination TEXT NOT NULL,
 detail_status TEXT NOT NULL DEFAULT 'pending',
 gps_status TEXT NOT NULL DEFAULT 'pending',
 detail_attempts INTEGER NOT NULL DEFAULT 0,
 gps_attempts INTEGER NOT NULL DEFAULT 0,
 detail_checked_at TEXT, gps_checked_at TEXT,
 last_gps_seen_at TEXT, last_error TEXT,
 PRIMARY KEY(source,source_id)
);
"""
def init(c):
    c.executescript(SCHEMA)

def set_service(c,direction_id,first,last,fare,source,updated_at):
    if any(v is not None and (not isinstance(v,str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",v)) for v in (first,last)):
        raise ValueError("invalid first or last departure")
    if not source or not updated_at:raise ValueError("missing service provenance")
    c.execute("""INSERT INTO direction_service VALUES(?,?,?,?,?,?)
      ON CONFLICT(direction_id) DO UPDATE SET first_departure=excluded.first_departure,
      last_departure=excluded.last_departure,fare=excluded.fare,source=excluded.source,updated_at=excluded.updated_at""",
      (direction_id,first,last,fare,source,updated_at))

def register_target(c,source,source_id,label,origin,destination):
    if not all(isinstance(v,str) and v.strip() for v in (source,source_id,label,origin,destination)):
        raise ValueError("missing target identity or endpoints")
    c.execute("""INSERT INTO acquisition_targets(source,source_id,label,origin,destination) VALUES(?,?,?,?,?)
      ON CONFLICT(source,source_id) DO UPDATE SET label=excluded.label,
      origin=excluded.origin,destination=excluded.destination""",
      (source,source_id,label,origin,destination))

def record_attempt(c,source,source_id,kind,status,checked_at,error=None):
    allowed={"detail":{"success","failed"},"gps":{"observed","empty","failed"}}
    if kind not in allowed or status not in allowed[kind]:raise ValueError("invalid acquisition result")
    stamp=dt.datetime.fromisoformat(checked_at)
    if stamp.tzinfo is None:raise ValueError("timezone required")
    checked_at=stamp.astimezone(dt.timezone.utc).isoformat()
    extra=",last_gps_seen_at=?" if kind=="gps" and status=="observed" else ""
    args=[status,checked_at,error]+([checked_at] if extra else [])+[source,source_id]
    result=c.execute(f"""UPDATE acquisition_targets SET {kind}_status=?,{kind}_attempts={kind}_attempts+1,
        {kind}_checked_at=?,last_error=?{extra} WHERE source=? AND source_id=?""",args)
    if result.rowcount!=1:raise ValueError("unknown acquisition target")

def list_targets(c):
    keys=("source","source_id","label","origin","destination","detail_status","gps_status",
          "detail_attempts","gps_attempts","detail_checked_at","gps_checked_at","last_gps_seen_at","last_error")
    return [dict(zip(keys,r)) for r in c.execute("SELECT "+",".join(keys)+" FROM acquisition_targets ORDER BY source,source_id")]

def direction_detail(c,direction_id):
    row=c.execute("""SELECT d.id,d.route_id,r.label,d.origin,d.destination,
      s.first_departure,s.last_departure,s.fare,s.source,s.updated_at
      FROM directions d JOIN routes r ON r.id=d.route_id
      LEFT JOIN direction_service s ON s.direction_id=d.id WHERE d.id=?""",(direction_id,)).fetchone()
    if not row:return None
    keys=("direction_id","route_id","name","origin","destination","first_departure","last_departure","fare","service_source","service_updated_at")
    result=dict(zip(keys,row))
    result["stops"]=[dict(zip(("position","platform_id","name","latitude","longitude"),r)) for r in c.execute(
      """SELECT s.position,p.id,p.label,p.latitude,p.longitude FROM direction_stops s
      JOIN platforms p ON p.id=s.platform_id WHERE s.direction_id=? ORDER BY s.position""",(direction_id,))]
    result["station_status"]="complete" if len(result["stops"])>=2 and [s["position"] for s in result["stops"]]==list(range(1,len(result["stops"])+1)) and result["stops"][0]["name"]==result["origin"] and result["stops"][-1]["name"]==result["destination"] else "unverified"
    return result

def expired_samples(c,as_of,retention_days=30,apply=False):
    if type(retention_days) is not int or retention_days<14:raise ValueError("retention must be at least 14 days")
    cutoff=(dt.date.fromisoformat(as_of)-dt.timedelta(days=retention_days)).isoformat()
    count=c.execute("SELECT count(*) FROM departure_samples WHERE sample_date<?",(cutoff,)).fetchone()[0]
    if apply:
        c.execute("DELETE FROM departure_samples WHERE sample_date<?",(cutoff,))
    return {"cutoff_exclusive":cutoff,"expired_rows":count,"applied":apply}
