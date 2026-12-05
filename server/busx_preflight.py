#!/usr/bin/env python3
"""Run offline regressions, real database coverage checks and local query timings.
No network calls, no database writes, no service changes.
"""
import argparse
import json
import sqlite3
import time
import unittest
from contextlib import closing
from pathlib import Path
from busx_api import dispatch, open_db
from busx_fusion import reconcile
from busx_arrivals import resolve_target

def audit(path):
    with closing(open_db(path)) as c:
        integrity=[r[0] for r in c.execute("PRAGMA integrity_check")]
        foreign=len(c.execute("PRAGMA foreign_key_check").fetchall())
        counts={t:c.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in (
            "busx_lines","busx_segments","busx_stations","busx_route_stops",
            "busx_source_mapping","verified_routes")}
        counts["segments_with_stops"]=c.execute("SELECT COUNT(DISTINCT segment_id) FROM busx_route_stops").fetchone()[0]
        counts["verified_live_segments"]=c.execute("""SELECT COUNT(DISTINCT busx_id)
            FROM busx_source_mapping WHERE entity_type='segment' AND source='chelaile' AND status='verified'""").fetchone()[0]
        target=resolve_target(c,"202617301149",11)
        counts["verified_physical_stations"]=c.execute("""SELECT COUNT(DISTINCT busx_id)
            FROM busx_source_mapping WHERE entity_type='station' AND source='chelaile'
            AND status='verified'""").fetchone()[0]
        plans={name:[r[3] for r in c.execute("EXPLAIN QUERY PLAN "+sql,args)] for name,sql,args in [
            ("occurrences","SELECT station_id FROM busx_route_stops WHERE segment_id=? ORDER BY position",("202617301149",)),
            ("relations","SELECT payload FROM official_relations WHERE segment_id=?",("17301149",)),
            ("station_routes","SELECT segment_id FROM busx_route_stops WHERE station_id=?",("20261607121472",))]}
        timings={}
        checks=[
            ("/v1/health",{}),
            ("/v1/lines",{"q":["D1001"]}),
            ("/v1/stations",{"q":["平水开发区"]}),
            ("/v1/stops/nearby",{"lat":["29.899761"],"lng":["120.627013"]}),
            ("/v1/segments/202617301149",{}),
            ("/v1/stations/20261607121472/routes",{}),
            ("/v1/segments/202617301149/live",{}),
            ("/v1/segments/202617301149/arrivals",{"position":["11"]})
        ]
        for route,q in checks:
            times=[]
            for _ in range(10):
                start=time.perf_counter()
                code,data=dispatch(c,route,q)
                times.append(round((time.perf_counter()-start)*1000,3))
                if code!=200: raise RuntimeError(f"{route}: {code}")
            timings[route]={"median_ms":sorted(times)[len(times)//2],"max_ms":max(times)}
        code,d=dispatch(c,"/v1/segments/202617301149",{})
        names=[x["name"] for x in d["stations"]]
        fixture=(len(names)==19 and names[0]=="平水公交站" and names[10]=="平水开发区"
                 and d["stations"][10]["station_id"]=="20261607121472")
        candidates=[{"source_id":r["source_id"],"status":r["status"],
                     "candidate_segment_id":r.get("candidate_segment_id"),
                     "best_match_positions":max((m["matched_positions"] for m in r["matches"]),default=0)}
                    for r in reconcile(c)]
        report={"integrity":integrity,"foreign_key_errors":foreign,"counts":counts,
                "d1001_static_fixture_ok":fixture,"local_query_timings":timings,
                "d1001_target_resolves":bool(target),"query_plans":plans,"reconciliation":candidates}
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return integrity==["ok"] and foreign==0 and fixture and bool(target)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    args=p.parse_args()
    suite=unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent),pattern="test_busx_*.py")
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.testsRun<31:
        raise SystemExit(1)
    if not audit(args.db):
        raise SystemExit(2)

if __name__=="__main__":
    main()
