#!/usr/bin/env python3
"""Conservative static recovery; never overwrites a populated or verified segment."""
from contextlib import nullcontext
from busx_maintenance import writer_lock
import argparse
import json
import sqlite3
import time
from pathlib import Path
from contextlib import closing
from collections import defaultdict
from busx_coverage import audit,integer
from busx_fusion import norm

def restore(c,apply=False):
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    try:
        report=audit(c)
        candidates={r["official_id"]:r for r in report["results"] if r["status"]=="offline_candidate"}
        # Do not touch approved directions even if their static stops disappeared.
        protected={r[0] for r in c.execute("""SELECT busx_id FROM busx_source_mapping
            WHERE entity_type='segment' AND status='verified'""")}
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_official_current'").fetchone():
            protected.update(r[0] for r in c.execute("SELECT segment_id FROM busx_official_current"))
        stations={str(oid):(bid,norm(name)) for oid,bid,name in c.execute(
            "SELECT official_id,id,name FROM busx_stations WHERE official_id IS NOT NULL")}
        grouped=defaultdict(lambda:defaultdict(set))
        for oid,raw in c.execute("SELECT segment_id,payload FROM official_relations"):
            if oid not in candidates: continue
            r=json.loads(raw)
            grouped[oid][integer(r.get("station_number"))].add((str(r.get("station_id") or ""),norm(r.get("station_name"))))
        restored=[]
        skipped=[]
        for oid,r in candidates.items():
            sid=r["segment_id"]
            if sid in protected:
                skipped.append({"segment_id":sid,"reason":"verified_direction_or_official_revision"})
                continue
            g=grouped[oid]
            if set(g)!=set(range(1,r["station_count"]+1)) or any(len(v)!=1 for v in g.values()):
                raise ValueError("candidate sequence changed")
            stops=[]
            for n in sorted(g):
                st,name=next(iter(g[n]))
                if st not in stations or stations[st][1]!=name:
                    raise ValueError("candidate station changed")
                stops.append((sid,n,stations[st][0],"official",str(n),"static_candidate"))
            if apply:
                if c.execute("SELECT 1 FROM busx_route_stops WHERE segment_id=?",(sid,)).fetchone():
                    raise ValueError("segment already populated")
                c.executemany("""INSERT INTO busx_route_stops
                    (segment_id,position,station_id,source,source_order,status) VALUES(?,?,?,?,?,?)""",stops)
                c.execute("UPDATE busx_segments SET start_name=?,end_name=? WHERE id=?",
                          (r["actual_start"],r["actual_end"],sid))
            restored.append({"segment_id":sid,"name":r["name"],"stations":len(stops),
                             "orientation":r["endpoint_orientation"]})
        if apply:
            if c.execute("PRAGMA foreign_key_check").fetchone(): raise ValueError("foreign key failure")
            if c.execute("PRAGMA integrity_check").fetchone()[0]!="ok": raise ValueError("integrity failure")
            c.commit()
        else: c.rollback()
        return {"applied":apply,"existing_segments":report["existing_segments"],
                "recoverable_segments":len(restored),"recoverable_stops":sum(r["stations"] for r in restored),
                "remaining_segments":report["missing_segments"]-len(restored),
                "reason_counts":report["reason_counts"],"restored":restored,"skipped":skipped}
    except BaseException:
        c.rollback()
        raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    path=Path(a.db).resolve()
    if not path.is_file(): p.error("database missing")
    with (writer_lock(path) if a.apply else nullcontext()), closing(sqlite3.connect(path.as_uri()+("?mode=rw" if a.apply else "?mode=ro"),uri=True,timeout=5)) as c:
        if a.apply:
            backup=path.with_name(path.name+".restore-backup-"+time.strftime("%Y%m%d-%H%M%S"))
            # Exclusive creation avoids clobbering an existing backup.
            with backup.open("xb"): pass
            with closing(sqlite3.connect(backup)) as b:
                c.backup(b)
                if b.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                    raise ValueError("backup integrity failure")
            print("BACKUP_OK:",backup,flush=True)
        print(json.dumps(restore(c,a.apply),ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
