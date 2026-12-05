#!/usr/bin/env python3
"""Apply an explicitly selected subset of a mapping review, never all by default."""
import argparse
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from busx_mapping_review import plan
from busx_backup import transfer
from busx_maintenance import writer_lock
from busx_arrivals import resolve_target
from busx_fusion import approval_matches

def clean(p):
    return {k:v for k,v in p.items() if k!="review_status"}

def apply_selection(c,review,selection,apply=False):
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    try:
        if review.get("identity_basis")!="physicalStId":
            raise ValueError("regenerate review with physical identity")
        fresh=plan(c)
        old={(r["segment_id"],r["source_id"]):r for r in review["directions"]}
        current={(r["segment_id"],r["source_id"]):r for r in fresh["directions"]}
        directions=[tuple(x) for x in selection.get("directions",[])]
        stops=[tuple(x) for x in selection.get("stops",[])]
        if not directions and not stops: raise ValueError("empty selection")
        if any(len(x)!=2 for x in directions) or any(len(x)!=3 or type(x[2]) is not int for x in stops):
            raise ValueError("selection format")
        if len(set(directions))!=len(directions) or len(set(stops))!=len(stops):
            raise ValueError("duplicate selection")
        keys=set(directions)|{x[:2] for x in stops}
        for key in keys:
            if key not in old or key not in current or old[key]!=current[key]:
                raise ValueError("review evidence changed: "+str(key))
        for key in directions:
            if current[key]["status"]!="review_candidate":
                raise ValueError("direction not a new candidate")
        selected=[]
        for sid,source,pos in stops:
            key=(sid,source)
            r=current[key]
            if key not in directions and r["status"]!="existing_mapping":
                raise ValueError("direction must be approved first")
            matches=[p for p in r["positions"] if p["order"]==pos]
            if len(matches)!=1 or matches[0]["review_status"] not in ("review_candidate","existing_mapping"):
                raise ValueError("stop not eligible")
            selected.append((sid,source,pos,clean(matches[0])))
        # Perform writes only after every selection is checked. Existing approved
        # direction evidence must still match; never replace it implicitly.
        for sid,source in directions:
            positions=[clean(p) for p in current[sid,source]["positions"]]
            payload=json.dumps(dict(scope="vehicle_direction_only",positions=positions),ensure_ascii=False)
            c.execute("""INSERT INTO busx_source_mapping VALUES('segment',?,'chelaile',?,'verified',?)
                ON CONFLICT(entity_type,busx_id,source,source_id) DO UPDATE SET status='verified',payload=excluded.payload""",
                (sid,source,payload))
            c.execute("UPDATE verified_routes SET status='verified' WHERE realtime_line_id=?",(source,))
        pairs=set()
        for sid,source,pos,p in selected:
            mapping=c.execute("""SELECT payload FROM busx_source_mapping WHERE entity_type='segment'
                AND busx_id=? AND source='chelaile' AND source_id=? AND status='verified'""",(sid,source)).fetchone()
            if not mapping or not approval_matches(json.loads(mapping[0]),[clean(x) for x in current[sid,source]["positions"]]):
                raise ValueError("direction approval changed")
            a,b=p["busx_station_id"],p["physical_station_id"]
            if not b: raise ValueError("missing physical identity")
            if c.execute("""SELECT 1 FROM busx_source_mapping WHERE entity_type='station_physical' AND source='chelaile'
                AND status='verified' AND ((busx_id=? AND source_id<>?) OR (source_id=? AND busx_id<>?))""",(a,b,b,a)).fetchone():
                raise ValueError("stop mapping conflict")
            if not c.execute("""SELECT 1 FROM busx_source_mapping WHERE entity_type='station_physical'
                AND busx_id=? AND source='chelaile' AND source_id=? AND status='verified'""",(a,b)).fetchone():
                payload=json.dumps(dict(segment_id=sid,source_id=source,position=pos,stop=p,applied=apply),ensure_ascii=False)
                c.execute("""INSERT INTO busx_source_mapping VALUES('station_physical',?,'chelaile',?,'verified',?)
                    ON CONFLICT(entity_type,busx_id,source,source_id) DO UPDATE SET status='verified',payload=excluded.payload""",(a,b,payload))
                pairs.add((a,b))
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_stop_recheck'").fetchone():
                c.execute("DELETE FROM busx_stop_recheck WHERE source_id=? AND position=?",(source,pos))
            if resolve_target(c,sid,pos) is None:
                raise ValueError("arrival target validation failed")
        if c.execute("PRAGMA foreign_key_check").fetchone(): raise ValueError("foreign key failure")
        result=dict(applied=apply,new_directions=len(directions),reviewed_stop_occurrences=len(stops),new_physical_pairs=len(pairs))
        if apply: c.commit()
        else: c.rollback()
        return result
    except BaseException:
        c.rollback()
        raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--review",required=True,type=Path)
    p.add_argument("--selection",required=True,type=Path)
    p.add_argument("--backup",type=Path)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--reviewed",action="store_true")
    a=p.parse_args()
    if a.apply and (not a.reviewed or not a.backup): p.error("explicit review and new backup path required")
    review=json.loads(a.review.read_text())
    selection=json.loads(a.selection.read_text())
    # Dry run uses a memory copy, including the actual writes followed by rollback.
    with writer_lock(a.db):
        if a.apply: transfer(a.db,a.backup)
        with closing(sqlite3.connect(a.db.resolve().as_uri()+("?mode=rw" if a.apply else "?mode=ro"),uri=True)) as src:
            if a.apply: result=apply_selection(src,review,selection,True)
            else:
                with closing(sqlite3.connect(":memory:")) as c:
                    src.backup(c)
                    result=apply_selection(c,review,selection)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
