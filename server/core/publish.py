"""Transactional import of explicitly approved direction mappings and samples.
Candidate exports are not accepted as approved input. No external requests.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
from catalog import connect, new_id, bind_direction, publish_samples

def apply(c, document):
    if document.get("schema") != 1 or not document.get("revision"):
        raise ValueError("publication schema/revision missing")
    records=document.get("directions")
    if not isinstance(records,list) or not records:
        raise ValueError("empty publication")
    seen=set()
    with c:
        c.execute("BEGIN IMMEDIATE")
        for row in records:
            sid=row["source_id"]
            if not isinstance(sid,str) or not sid.strip() or sid in seen:
                raise ValueError("invalid or duplicate source id")
            seen.add(sid)
            evidence=row["evidence"]
            if evidence.get("status")!="approved" or not evidence.get("reference"):
                raise ValueError("explicit approval evidence required")
            name,origin,dest=(row[k] for k in ("name","origin","destination"))
            if not all(isinstance(x,str) and x.strip() for x in (name,origin,dest)):
                raise ValueError("missing metadata")
            existing=c.execute("""SELECT d.id,d.route_id,d.origin,d.destination
                FROM direction_sources s JOIN directions d ON d.id=s.direction_id
                WHERE s.source='chelaile' AND s.source_id=?""",(sid,)).fetchone()
            if existing:
                did,rid,old_o,old_d=existing
                if (old_o,old_d)!=(origin,dest):
                    raise ValueError("endpoint revision requires explicit migration")
                c.execute("UPDATE routes SET label=? WHERE id=?",(name,rid))
            else:
                rid=row.get("route_id") or new_id()
                if not c.execute("SELECT 1 FROM routes WHERE id=?",(rid,)).fetchone():
                    c.execute("INSERT INTO routes VALUES(?,?)",(rid,name))
                did=new_id()
                c.execute("INSERT INTO directions VALUES(?,?,?,?)",(did,rid,origin,dest))
                bind_direction(c,"chelaile",sid,did,evidence)
            samples=row["samples"]
            if not isinstance(samples,list) or not samples:
                raise ValueError("missing samples")
            dates=set()
            for sample in samples:
                day=sample["date"]
                if day in dates:raise ValueError("duplicate sample date")
                dates.add(day)
                publish_samples(c,did,day,sample["departures"],evidence)
        c.execute("""INSERT INTO publication VALUES(1,?,?)
            ON CONFLICT(singleton) DO UPDATE SET revision=excluded.revision,published_at=excluded.published_at""",
            (document["revision"],dt.datetime.now(dt.timezone.utc).isoformat()))
        if c.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("foreign key violation")
    return len(seen)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--input",required=True,type=Path)
    a=p.parse_args()
    raw=a.input.read_bytes()
    doc=json.loads(raw)
    c=connect(a.db)
    try: print(json.dumps({"published_directions":apply(c,doc),"input_sha256":hashlib.sha256(raw).hexdigest()}))
    finally:c.close()

if __name__=="__main__":main()
