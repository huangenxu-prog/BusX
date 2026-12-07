"""Replay independently verified candidate station repairs onto a fresh live DB copy.
Read-only inputs; never replace the live catalogue or approve real-time mappings.
"""
import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from app_http import read_only
from business_http import latest
from segment_bridge import bridge,audit
from reconcile import norm

def exists(db,name):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone())
def segment(db,sid):
    return db.execute("""SELECT id,official_id,line_id,start_name,end_name,status,payload
        FROM busx_segments WHERE id=?""",(sid,)).fetchone()
def sequence(db,sid):
    return list(db.execute("SELECT position,station_id FROM busx_route_stops WHERE segment_id=? ORDER BY position",(sid,)))
def protected(db,sid):
    if exists(db,"busx_retired_segments") and db.execute("SELECT 1 FROM busx_retired_segments WHERE id=?",(sid,)).fetchone():return "retired"
    if db.execute("SELECT 1 FROM busx_source_mapping WHERE entity_type='segment' AND busx_id=? AND status='verified'",(sid,)).fetchone():return "verified_live_mapping"
    if exists(db,"busx_official_current") and db.execute("SELECT 1 FROM busx_official_current WHERE segment_id=?",(sid,)).fetchone():return "official_revision"
    return None
def endpoints(row):
    return tuple(norm(x) for x in row[3:5])
def original_payload(db,row):
    try:
        raw=json.loads(row[6])
        if str(raw.get("id"))!=row[1]:return False
        parent=db.execute("SELECT official_id,name FROM busx_lines WHERE id=?",(row[2],)).fetchone()
        if not parent or str(raw.get("line_id"))!=str(parent[0]) or norm(raw.get("line_name"))!=norm(parent[1]):return False
        target="-".join(endpoints(row))
        if target not in (norm(raw.get("line_up")),norm(raw.get("line_down"))):return False
        return any(json.loads(p)==raw for p, in db.execute("SELECT payload FROM official_lines WHERE segment_id=?",(row[1],)))
    except (TypeError,ValueError,AttributeError):return False
def apply_repairs(dst,source,mapping):
    changes=[];skipped=Counter()
    for row in mapping["directions"]:
        if row["status"]!="unique_candidate":continue
        match=row["matches"][0];sid=match["segment_id"]
        want=[(p["position"],p["station_id"]) for p in match["positions"]]
        new=segment(source,sid);old=segment(dst,sid)
        def skip(reason):skipped[reason]+=1
        if not new or sequence(source,sid)!=want:raise ValueError("candidate catalogue mismatch")
        oldseq=sequence(dst,sid)
        if old and oldseq==want and old[:5]==new[:5]:
            skip("already_present");continue
        if oldseq:
            skip("populated_sequence_protected");continue
        reason=protected(dst,sid)
        if reason:skip(reason);continue
        if old and (old[:3]!=new[:3] or endpoints(old) not in (endpoints(new),endpoints(new)[::-1])):
            skip("segment_identity_changed");continue
        line=source.execute("SELECT official_id,name FROM busx_lines WHERE id=?",(new[2],)).fetchone()
        if not line or dst.execute("SELECT official_id,name FROM busx_lines WHERE id=?",(new[2],)).fetchone()!=line:
            skip("parent_changed_or_missing");continue
        station_ok=True
        for p in match["positions"]:
            expected=[(p["station_id"],)]
            for db in (source,dst):
                if db.execute("SELECT id FROM busx_stations WHERE official_id=?",(p["official_station_id"],)).fetchall()!=expected:
                    station_ok=False
        if not station_ok:
            skip("station_identity_changed");continue
        if not old:
            if dst.execute("SELECT 1 FROM busx_segments WHERE official_id=?",(new[1],)).fetchone() or sid!="2026"+new[1] or not original_payload(dst,new):
                skip("new_segment_evidence_missing");continue
            if any((norm(a),norm(b))==endpoints(new) for a,b in dst.execute("SELECT start_name,end_name FROM busx_segments WHERE line_id=?",(new[2],))):
                skip("same_direction_exists");continue
            dst.execute("INSERT INTO busx_segments (id,official_id,line_id,start_name,end_name,status,payload) VALUES(?,?,?,?,?,'static_candidate',?)",(*new[:5],new[6]))
            action="insert_segment"
        else:
            dst.execute("UPDATE busx_segments SET start_name=?,end_name=? WHERE id=?",(new[3],new[4],sid))
            action="fill_sequence"
        dst.executemany("""INSERT INTO busx_route_stops(segment_id,position,station_id,source_order,source,status)
            VALUES(?,?,?,?,'official','static_candidate')""",((sid,p,st,str(p)) for p,st in want))
        changes.append({"segment_id":sid,"direction_id":row["direction_id"],"action":action,"stops":len(want),"old_endpoints":list(old[3:5]) if old else None,"new_endpoints":list(new[3:5])})
    return changes,dict(skipped)

def match_map(mapping):
    return {r["direction_id"]:r["matches"] for r in mapping["directions"] if r["status"]=="unique_candidate"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("live","source","business","analysis","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--date")
    a=p.parse_args()
    live=a.live.resolve(strict=True);source=a.source.resolve(strict=True)
    business,pointer=latest(a.business)
    stage=(a.analysis/pointer["run_id"]/"stage.db").resolve(strict=True)
    if live==source or a.output.exists():p.error("distinct inputs and new output directory required")
    a.output.mkdir(mode=0o700)
    path=a.output/"catalogue.sqlite3"
    with closing(read_only(live)) as current,closing(read_only(source)) as src,closing(read_only(business)) as c,closing(read_only(stage)) as s,closing(sqlite3.connect(path)) as dst:
        current.backup(dst)
        dst.execute("PRAGMA foreign_keys=ON")
        for db in (src,c,s):db.execute("BEGIN")
        before=bridge(c,dst,s);candidate=bridge(c,src,s)
        with dst:
            changes,skipped=apply_repairs(dst,src,candidate)
            after=bridge(c,dst,s);old=match_map(before);new=match_map(after)
            if any(new.get(k)!=v for k,v in old.items()):raise ValueError("existing unique mapping would change")
            if any(new.get(r["direction_id"])!=match_map(candidate)[r["direction_id"]] for r in changes):raise ValueError("repair mapping not preserved")
            if dst.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or dst.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("database integrity failure")
        report={"status":"migration_preview_only","publication":"disabled","live_source":str(live),"run_id":pointer["run_id"],"before":before["counts"],"after":after["counts"],"matched_stop_occurrences":after["matched_stop_occurrences"],"changes":changes,"skipped":skipped,"added_stops":sum(r["stops"] for r in changes)}
        if a.date:report["reference_audit"]=audit(c,after,a.date)
    (a.output/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({**report,"changes":dict(Counter(r["action"] for r in changes))},ensure_ascii=False))
    print("MIGRATION_PREVIEW_OK",a.output)
if __name__=="__main__":main()
