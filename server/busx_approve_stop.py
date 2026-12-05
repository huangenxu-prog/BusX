"""Approve a single independently reviewed physical stop; no bulk activation."""
from contextlib import nullcontext
from busx_maintenance import writer_lock
import argparse
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from busx_fusion import reconcile

def approve_stop(c,source,segment,position,official_stop,source_stop,apply=False):
    c.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    try:
        mapping=c.execute("""SELECT payload FROM busx_source_mapping WHERE entity_type='segment'
            AND busx_id=? AND source='chelaile' AND source_id=? AND status='verified'""",(segment,source)).fetchone()
        if not mapping or not c.execute("SELECT 1 FROM verified_routes WHERE realtime_line_id=? AND status='verified'",(source,)).fetchone():
            raise ValueError("route not approved")
        routes=list(reconcile(c))
        candidates=[r for r in routes if r["source_id"]==source and r.get("candidate_segment_id")==segment]
        if len(candidates)!=1: raise ValueError("route changed")
        m=next(m for m in candidates[0]["matches"] if m["segment_id"]==segment)
        approval=json.loads(mapping[0])
        if approval.get("scope")!="vehicle_direction_only" or approval.get("positions")!=m["positions"]:
            raise ValueError("approval changed")
        p=next((x for x in m["positions"] if x["order"]==position),None)
        if not p or p["busx_station_id"]!=official_stop or p["source_station_id"]!=source_stop or p["coordinate_status"]!="within_30m":
            raise ValueError("stop identity or coordinate review failed")
        actual=c.execute("SELECT station_id FROM busx_route_stops WHERE segment_id=? AND position=?",(segment,position)).fetchone()
        if not actual or actual[0]!=official_stop: raise ValueError("static stop changed")
        if c.execute("""SELECT 1 FROM busx_source_mapping WHERE entity_type='station' AND source='chelaile'
            AND status='verified' AND ((busx_id=? AND source_id<>?) OR (source_id=? AND busx_id<>?))""",
            (official_stop,source_stop,source_stop,official_stop)).fetchone():
            raise ValueError("conflicting stop mapping")
        report={"segment_id":segment,"source_id":source,"position":position,"stop":p,"applied":apply}
        if apply:
            c.execute("""INSERT INTO busx_source_mapping VALUES('station',?,'chelaile',?,'verified',?)
                ON CONFLICT(entity_type,busx_id,source,source_id) DO UPDATE SET status='verified',payload=excluded.payload""",
                (official_stop,source_stop,json.dumps(report,ensure_ascii=False)))
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_stop_recheck'").fetchone():
                c.execute("DELETE FROM busx_stop_recheck WHERE source_id=? AND position=?",(source,position))
            c.commit()
        else: c.rollback()
        return report
    except BaseException:
        c.rollback()
        raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--source-id",required=True)
    p.add_argument("--segment-id",required=True)
    p.add_argument("--position",type=int,required=True)
    p.add_argument("--station-id",required=True)
    p.add_argument("--source-station-id",required=True)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--reviewed",action="store_true")
    a=p.parse_args()
    if a.apply and not a.reviewed: p.error("explicit physical stop review required")
    path=Path(a.db).resolve()
    if not path.is_file(): p.error("database missing")
    with (writer_lock(path) if a.apply else nullcontext()), closing(sqlite3.connect(path.as_uri()+("?mode=rw" if a.apply else "?mode=ro"),uri=True)) as c:
        print(json.dumps(approve_stop(c,a.source_id,a.segment_id,a.position,a.station_id,a.source_station_id,a.apply),ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
