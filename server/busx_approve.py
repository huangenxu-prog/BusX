#!/usr/bin/env python3
"""Approve one explicitly reviewed route, never bulk activate candidates."""
from contextlib import nullcontext
from busx_maintenance import writer_lock
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from busx_fusion import reconcile

def approve(c, source, segment, apply=False):
    c.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    try:
        results=list(reconcile(c))
        selected=[r for r in results if r["source_id"]==source and r.get("candidate_segment_id")==segment]
        if len(selected)!=1:
            raise ValueError("no unique sequence candidate")
        if any(r["source_id"]!=source and r.get("candidate_segment_id")==segment for r in results):
            raise ValueError("competing source direction")
        match=next(m for m in selected[0]["matches"] if m["segment_id"]==segment)
        positions=match["positions"]
        actual=c.execute("SELECT position,station_id FROM busx_route_stops WHERE segment_id=? ORDER BY position",(segment,)).fetchall()
        expected=[(p["order"],p["busx_station_id"]) for p in positions]
        if [tuple(r) for r in actual]!=expected:
            raise ValueError("published static sequence differs")
        conflict=c.execute("""SELECT 1 FROM busx_source_mapping WHERE entity_type='segment'
            AND source='chelaile' AND status='verified' AND
            ((busx_id=? AND source_id<>?) OR (source_id=? AND busx_id<>?))""",
            (segment,source,source,segment)).fetchone()
        if conflict: raise ValueError("existing verified mapping conflict")
        report={"source_id":source,"segment_id":segment,"station_count":len(positions),
                "coordinate_candidates":sum(p["coordinate_status"]=="within_30m" for p in positions),
                "coordinate_review":[p for p in positions if p["coordinate_status"]!="within_30m"],
                "arrival_enabled":False,"applied":apply}
        if apply:
            c.execute("""INSERT INTO busx_source_mapping VALUES('segment',?,'chelaile',?,'verified',?)
                ON CONFLICT(entity_type,busx_id,source,source_id) DO UPDATE SET status='verified',payload=excluded.payload""",
                (segment,source,json.dumps({"scope":"vehicle_direction_only","positions":positions},ensure_ascii=False)))
            c.execute("UPDATE verified_routes SET status='verified' WHERE realtime_line_id=?",(source,))
            c.commit()
        else:
            c.rollback()
        return report
    except BaseException:
        c.rollback()
        raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--source-id",required=True)
    p.add_argument("--segment-id",required=True)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--reviewed",action="store_true")
    a=p.parse_args()
    if a.apply and not a.reviewed: p.error("explicit review required")
    path=Path(a.db).resolve()
    if not path.is_file(): p.error("database missing")
    with (writer_lock(path) if a.apply else nullcontext()), closing(sqlite3.connect(path.as_uri()+("?mode=rw" if a.apply else "?mode=ro"),uri=True,timeout=5)) as c:
        print(json.dumps(approve(c,a.source_id,a.segment_id,a.apply),ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
