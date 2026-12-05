#!/usr/bin/env python3
"""Compare normal-stop coverage with and without special entries in an in-memory copy.
A candidate is conditional: no special entry is interpreted as a physical stop,
and no result is eligible for publication or realtime approval by this tool.
"""
import argparse
import json
import sqlite3
from pathlib import Path
from collections import Counter
from contextlib import closing
from busx_detail import validate
from busx_govern import govern

def project(source, raw):
    d=validate(source,json.loads(raw))
    normal=[s for s in d["stations"] if str(s["order"])!="999"]
    extra=[dict(s,index=i) for i,s in enumerate(d["stations"]) if str(s["order"])=="999"]
    if not extra or len(normal)<2:
        return None
    projected=dict(d,stations=normal)
    validate(source,projected)
    return projected,extra

def review(c):
    base=govern(c)
    prior={r["segment_id"]:r for r in base["segments"]}
    # Preserve all source claims, including already published directions.
    extras={}
    with closing(sqlite3.connect(":memory:")) as copy:
        c.backup(copy)
        for source,raw in list(copy.execute("SELECT realtime_line_id,payload FROM verified_routes")):
            try: result=project(source,raw)
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError): continue
            if result is None: continue
            projected,extra=result
            extras[source]=extra
            copy.execute("UPDATE verified_routes SET payload=?,station_count=? WHERE realtime_line_id=?",
                         (json.dumps(projected,ensure_ascii=False),len(projected["stations"]),source))
        copy.commit()
        trial=govern(copy)
    candidates=[]
    changed=[]
    for r in trial["segments"]:
        old=prior[r["segment_id"]]
        if r["decision"]!=old["decision"] or r["source_ids"]!=old["source_ids"]:
            changed.append(dict(segment_id=r["segment_id"],name=r["name"],
                before=old["decision"],after=r["decision"],source_ids=r["source_ids"]))
        if r["decision"]=="recover" and old["decision"]!="recover" and any(s in extras for s in r["source_ids"]):
            candidates.append(dict(segment_id=r["segment_id"],name=r["name"],source_ids=r["source_ids"],
                endpoints=r["endpoints"],normal_stations=len(r["stations"]),
                special_entries={s:extras[s] for s in r["source_ids"] if s in extras},
                status="conditional_review_only"))
    return dict(special_routes=len(extras),special_entries=sum(map(len,extras.values())),
        baseline=base["counts"],conditional=trial["counts"],conditional_new_segments=len(candidates),
        conditional_new_stops=sum(r["normal_stations"] for r in candidates),
        existing_decision_changes=[r for r in changed if r["before"]=="confirmed"],
        candidates=candidates,all_changes=changed,
        special_inventory=extras,publication_allowed=False)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--report",required=True,type=Path)
    a=p.parse_args()
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        result=review(c)
    with a.report.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k not in ("candidates","all_changes","special_inventory")},ensure_ascii=False,indent=2))
    print("REPORT:",a.report)

if __name__=="__main__":
    main()
