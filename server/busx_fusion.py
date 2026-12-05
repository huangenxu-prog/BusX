#!/usr/bin/env python3
"""Offline reconciliation of the existing BusX staging database.

Never modifies official source tables or activates live mappings.
Run without --apply to preview; --apply writes a separate candidate table.
"""
import argparse
import json
import math
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

def norm(value):
    return "".join(unicodedata.normalize("NFKC", str(value or "")).split())

def official_id(value):
    value = str(value or "").strip()
    if value in ("", "0", "999"):
        raise ValueError("invalid official identifier")
    return "2026" + value

def distance(a, b, x, y):
    a,b,x,y = map(math.radians, (a,b,x,y))
    h = math.sin((x-a)/2)**2 + math.cos(a)*math.cos(x)*math.sin((y-b)/2)**2
    return 12742000*math.asin(math.sqrt(min(1,max(0,h))))

def point(row, lat, lon):
    try:
        a,b = float(row[lat]),float(row[lon])
        if 29 <= a <= 31 and 119 <= b <= 122:
            return a,b
    except (ValueError, TypeError, KeyError):
        pass
    return None

def route_name(s):
    s=norm(s).upper()
    if s.startswith("地铁专线"):
        s=s[len("地铁专线"):]
    elif s.startswith("地铁D"):
        s=s[len("地铁"):]
    return s.removesuffix("路")

def reconcile(conn):
    segments = defaultdict(list)
    for bid, oid, name in conn.execute(
        "SELECT s.id,s.official_id,l.name FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id"):
        segments[route_name(name)].append((bid,oid))
    stations = {oid:(bid,name,lat,lon) for oid,bid,name,lat,lon in conn.execute(
        "SELECT official_id,id,name,latitude,longitude FROM busx_stations WHERE official_id IS NOT NULL")}
    for lid,payload in conn.execute("SELECT realtime_line_id,payload FROM verified_routes"):
        d=json.loads(payload)
        line=d["line"]
        stops=d["stations"]
        normal=[s for s in stops if str(s.get("order"))!="999"]
        special=[s for s in stops if str(s.get("order"))=="999"]
        result={"source_id":lid,"name":line.get("name"),"status":"unresolved","matches":[]}
        if (str(line.get("lineId"))!=lid or len(normal)<2 or
            [str(s.get("order")) for s in normal]!=[str(i) for i in range(1,len(normal)+1)] or
            str(line.get("stationsNum"))!=str(len(normal)) or
            norm(normal[0].get("sn"))!=norm(line.get("startSn")) or
            norm(normal[-1].get("sn"))!=norm(line.get("endSn"))):
            result["reason"]="invalid_detail"
            yield result
            continue
        for bid,oid in segments[route_name(line.get("name"))]:
            groups=defaultdict(dict)
            for raw, in conn.execute("SELECT payload FROM official_relations WHERE segment_id=?",(oid,)):
                r=json.loads(raw)
                try: n=int(r["station_number"])
                except (ValueError,TypeError,KeyError): continue
                groups[n][(str(r.get("station_id")),norm(r.get("station_name")))]=r
            # Only compare actual forward station order; never reverse physical stops.
            matches=[]
            positions=[]
            for s in normal:
                n=int(s["order"])
                p=point(s,"wgsLat","wgsLng")
                options=[]
                group=groups.get(n,{})
                for (sid,name),r in group.items():
                    if sid not in stations or name!=norm(s.get("sn")):
                        continue
                    bid_station,station_name,lat,lon=stations[sid]
                    if norm(station_name)!=name: continue
                    q=point({"lat":lat,"lon":lon},"lat","lon")
                    m=distance(*p,*q) if p and q else None
                    options.append((sid,bid_station,m,q))
                if len(group)==1 and len(options)==1 and s.get("sId"):
                    sid,bid_station,m,q=options[0]
                    item={"order":n,"official_station_id":sid,"busx_station_id":bid_station,
                          "source_station_id":str(s["sId"]),
                          "distance_m":round(m,2) if m is not None else None,
                          "official_coordinate":list(q) if q else None,"source_coordinate":list(p) if p else None,
                          "coordinate_status":"within_30m" if m is not None and m<=30 else "review"}
                    positions.append(item)
                    if item["coordinate_status"]=="within_30m":
                        matches.append(item)
            sequence_exact=(set(groups)==set(range(1,len(normal)+1)) and
                   len(positions)==len(normal))
            exact=sequence_exact and len(matches)==len(normal)
            result["matches"].append({"segment_id":bid,"official_segment_id":oid,
                "matched_positions":len(matches),"total_positions":len(normal),
                "exact_candidate":exact,"sequence_candidate":sequence_exact,
                "sequence_positions":len(positions),"positions":positions})
        result["matches"].sort(key=lambda m:(m["sequence_positions"],m["matched_positions"],m["segment_id"]),reverse=True)
        exact=[m for m in result["matches"] if m["sequence_candidate"]]
        result["special_stops"]=special
        if len(exact)==1 and not special:
            result["status"]="strict_candidate" if exact[0]["exact_candidate"] else "sequence_candidate_coordinate_review"
            result["candidate_segment_id"]=exact[0]["segment_id"]
        else:
            result["reason"]="requires_review"
        yield result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--apply",action="store_true",help="persist audit candidates only")
    args=p.parse_args()
    path=Path(args.db).resolve()
    if not path.is_file(): p.error("database missing")
    c=sqlite3.connect(path.as_uri()+("?mode=rw" if args.apply else "?mode=ro"),uri=True)
    try:
        rows=list(reconcile(c))
        if args.apply:
            with c:
                c.execute("""CREATE TABLE IF NOT EXISTS busx_reconciliation_candidates(
                    source_id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL)""")
                c.execute("DELETE FROM busx_reconciliation_candidates")
                c.executemany("INSERT INTO busx_reconciliation_candidates VALUES(?,?,?)",
                    ((r["source_id"],r["status"],json.dumps(r,ensure_ascii=False)) for r in rows))
        print(json.dumps({"routes":len(rows),"status":dict(Counter(r["status"] for r in rows)),
                          "results":rows},ensure_ascii=False))
    finally:
        c.close()

if __name__=="__main__":
    main()
