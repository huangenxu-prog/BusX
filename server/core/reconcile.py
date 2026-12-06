"""Offline cross-source direction candidates. Never activates mappings.

Exact normalized endpoints and route labels are candidate evidence, not proof
of physical identity. Preserve conflicts rather than picking a best guess.
"""
import argparse
import json
import re
import unicodedata
import sqlite3
from pathlib import Path
from contextlib import closing
from collections import defaultdict,Counter

def norm(v):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(v or ""))).upper()

def route_key(v):
    s=norm(v)
    if s.startswith("地铁专线"):s=s[len("地铁专线"):]
    elif s.startswith("地铁D"):s=s[len("地铁"):]
    return s.removesuffix("路")

def review(c,details):
    if not isinstance(details,list):raise ValueError("details must be an array")
    active=c.execute("SELECT digest FROM active_snapshots WHERE kind='lines'").fetchone()
    if not active:raise ValueError("missing active official lines snapshot")
    index=defaultdict(set)
    for oid,name,o,d in c.execute("SELECT official_id,label,origin,destination FROM route_endpoints WHERE digest=?",active):
        index[(route_key(name),norm(o),norm(d))].add((oid,o,d))
    seen=set()
    reports=[]
    for row in details:
        line=row.get("line") or {}
        sid=line.get("lineId")
        if not isinstance(sid,str) or not sid.strip() or sid in seen:
            raise ValueError("missing or duplicate source direction id")
        seen.add(sid)
        name,o,d=[line.get(k) for k in ("name","startSn","endSn")]
        key=(route_key(name),norm(o),norm(d))
        options=sorted(index.get(key,set())) if all(key) else []
        reports.append(dict(source_id=sid,name=name,origin=o,destination=d,
            status="unique_candidate" if len(options)==1 else "ambiguous" if options else "unmatched",
            candidates=[dict(official_id=i,origin=a,destination=b) for i,a,b in options],
            official_snapshot=active[0]))
    # Distinct upstream IDs claiming the same official direction are unresolved.
    reverse=defaultdict(list)
    for row in reports:
        if row["status"]=="unique_candidate":
            option=row["candidates"][0]
            reverse[(option["official_id"],norm(option["origin"]),norm(option["destination"]))].append(row)
    for rows in reverse.values():
        if len(rows)>1:
            for row in rows:row["status"]="source_conflict"
    return {"counts":dict(Counter(r["status"] for r in reports)),"directions":reports}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--details",required=True,type=Path)
    a=p.parse_args()
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        print(json.dumps(review(c,json.loads(a.details.read_text())),ensure_ascii=False,indent=2))
if __name__=="__main__":main()
