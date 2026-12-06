"""Apply only fresh empty-sequence candidates to a new isolated SQLite copy.

Never writes source catalogue or changes live services. Any schema constraint,
mapping regression or unexpected row count aborts the isolated transaction.
"""
import argparse
import json
import sqlite3
import tempfile
import os
from contextlib import closing
from pathlib import Path
from app_mapping import review
from supplement_review import diagnose

def apply_copy(candidate,dest):
    before=review(candidate,dest)
    proposals=diagnose(candidate,dest)
    rows=[r for r in proposals["directions"] if r["status"]=="empty_sequence_candidate"]
    expected=sum(len(r["proposed_stops"]) for r in rows)
    previous={r["direction_id"]:r["matches"] for r in before["directions"] if r["status"]=="unique_candidate"}
    with dest:
        dest.execute("BEGIN IMMEDIATE")
        count=dest.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0]
        for r in rows:
            sid=r["segment_id"]
            if dest.execute("SELECT 1 FROM busx_route_stops WHERE segment_id=?",(sid,)).fetchone():
                raise ValueError("target sequence no longer empty")
            # Follow the existing official static-candidate provenance contract in busx_govern.py.
            dest.executemany("""INSERT INTO busx_route_stops
                (segment_id,position,station_id,source,source_order,status)
                VALUES(?,?,?,'official',?,'static_candidate')""",
                [(sid,s["position"],s["station_id"],str(s["position"])) for s in r["proposed_stops"]])
        if dest.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0]!=count+expected:
            raise ValueError("unexpected station count")
        after=review(candidate,dest)
        mapped={r["direction_id"]:r["matches"] for r in after["directions"] if r["status"]=="unique_candidate"}
        if any(mapped.get(d)!=m for d,m in previous.items()):
            raise ValueError("existing mapping regression")
        for r in rows:
            m=mapped.get(r["direction_id"])
            if not m or m[0]["segment_id"]!=r["segment_id"]:raise ValueError("new mapping not unique")
        if dest.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise ValueError("integrity check failed")
        if dest.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("foreign key check failed")
    return {"status":"isolated_copy_only","publication":"disabled",
            "before":before["counts"],"after":after["counts"],
            "added_directions":len(rows),"added_stop_occurrences":expected}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("candidate","legacy","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    cp=a.candidate.resolve(strict=True);lp=a.legacy.resolve(strict=True)
    out=a.output.absolute()
    if cp==lp or out.exists() or out.is_symlink() or out.resolve() in (cp,lp):
        p.error("separate inputs and new output required")
    if out.parent.resolve() in (cp.parent,lp.parent):p.error("isolated output directory required")
    fd,name=tempfile.mkstemp(prefix=".supplement-",dir=out.parent);os.close(fd)
    try:
        with closing(sqlite3.connect(cp.as_uri()+"?mode=ro",uri=True)) as c,closing(sqlite3.connect(lp.as_uri()+"?mode=ro",uri=True)) as l,closing(sqlite3.connect(name)) as d:
            c.execute("BEGIN")
            l.backup(d)
            d.execute("PRAGMA foreign_keys=ON")
            result=apply_copy(c,d)
        os.link(name,out)
        print(json.dumps(dict(result,output=str(out)),ensure_ascii=False))
    finally:
        os.unlink(name)

if __name__=="__main__":main()
