#!/usr/bin/env python3
"""Internal read-only BusX catalog API. No live claims from candidate mappings."""
import argparse
import json
import sqlite3
import math
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from busx_fusion import distance

def rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql,args)]

def integer(q,key,default,low,high):
    v=int(q.get(key,[str(default)])[0])
    if not low<=v<=high: raise ValueError(key)
    return v

def search_term(q):
    v=q.get("q",[""])[0].strip()
    if len(v)>100: raise ValueError("q")
    return "%"+v.replace("!","!!").replace("%","!%").replace("_","!_")+"%"

def dispatch(c,path,q):
    limit=integer(q,"limit",50,1,100)
    offset=integer(q,"offset",0,0,100000)
    if path=="/v1/health":
        return 200,{"status":"ok","database":"staging","live_enabled":False,
            "route_coverage":c.execute("SELECT COUNT(DISTINCT segment_id) FROM busx_route_stops").fetchone()[0]}
    if path=="/v1/lines":
        return 200,{"items":rows(c,"""SELECT l.id,l.official_id,l.name,l.status,
            (SELECT COUNT(*) FROM busx_segments s WHERE s.line_id=l.id) AS segment_count
            FROM busx_lines l WHERE l.name LIKE ? ESCAPE '!'
            AND EXISTS(SELECT 1 FROM busx_segments s WHERE s.line_id=l.id)
            ORDER BY l.name,l.id LIMIT ? OFFSET ?""",(search_term(q),limit,offset)),
            "catalog_status":"candidate"}
    if path=="/v1/stations":
        return 200,{"items":rows(c,"""SELECT id,official_id,name,latitude,longitude,status
            FROM busx_stations WHERE name LIKE ? ESCAPE '!' ORDER BY name,id LIMIT ? OFFSET ?""",
            (search_term(q),limit,offset))}
    if path=="/v1/stops/nearby":
        lat=float(q["lat"][0]); lon=float(q["lng"][0])
        radius=integer(q,"radius",1000,1,3000)
        if not (29<=lat<=31 and 119<=lon<=122): raise ValueError("coordinates")
        dy=radius/110000; dx=radius/(110000*math.cos(math.radians(lat)))
        items=rows(c,"""SELECT id,official_id,name,latitude,longitude,status FROM busx_stations
            WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?""",
            (lat-dy,lat+dy,lon-dx,lon+dx))
        for r in items:
            r["distance_m"]=round(distance(lat,lon,r["latitude"],r["longitude"]),1)
        items=sorted((r for r in items if r["distance_m"]<=radius),key=lambda r:(r["distance_m"],r["id"]))
        return 200,{"items":items[offset:offset+limit],"coordinate_status":"source_unverified"}
    parts=path.strip("/").split("/")
    if len(parts)==3 and parts[:2]==["v1","lines"]:
        lid=parts[2]
        items=rows(c,"SELECT id,official_id,name,status FROM busx_lines WHERE id=?",(lid,))
        if not items: return 404,{"error":"not_found"}
        return 200,{"line":items[0],"segments":rows(c,"""SELECT id,official_id,start_name,end_name,status
            FROM busx_segments WHERE line_id=? ORDER BY id""",(lid,))}
    if len(parts)==3 and parts[:2]==["v1","segments"]:
        sid=parts[2]
        items=rows(c,"""SELECT id,official_id,line_id,start_name,end_name,status
            FROM busx_segments WHERE id=?""",(sid,))
        if not items: return 404,{"error":"not_found"}
        stops=rows(c,"""SELECT r.position,r.source,r.source_order,r.status,s.id AS station_id,
            s.name,s.latitude,s.longitude FROM busx_route_stops r JOIN busx_stations s
            ON s.id=r.station_id WHERE r.segment_id=? ORDER BY r.position""",(sid,))
        return 200,{"segment":items[0],"stations":stops,"station_status":"static_candidate" if stops else "unavailable",
            "live":{"status":"not_verified","vehicles":None,"arrivals":None}}
    if len(parts)==4 and parts[:2]==["v1","stations"] and parts[3]=="routes":
        sid=parts[2]
        if not c.execute("SELECT 1 FROM busx_stations WHERE id=?",(sid,)).fetchone():
            return 404,{"error":"not_found"}
        return 200,{"items":rows(c,"""SELECT r.position,r.segment_id,l.name,s.start_name,s.end_name,r.status
            FROM busx_route_stops r JOIN busx_segments s ON s.id=r.segment_id
            JOIN busx_lines l ON l.id=s.line_id WHERE r.station_id=?
            ORDER BY l.name,r.segment_id,r.position LIMIT ? OFFSET ?""",(sid,limit,offset)),
            "coverage":"partial_static_candidates","live_enabled":False}
    return 404,{"error":"not_found"}

def open_db(path):
    c=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="/opt/busx-fusion/busx_staging.sqlite3")
    p.add_argument("--port",type=int,default=8788)
    args=p.parse_args()
    with closing(open_db(args.db)) as c:
        dispatch(c,"/v1/health",{})
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                u=urlsplit(self.path)
                if len(self.path)>4096: raise ValueError("request length")
                with closing(open_db(args.db)) as c:
                    code,data=dispatch(c,unquote(u.path),parse_qs(u.query,max_num_fields=20))
            except (ValueError,KeyError,OverflowError):
                code,data=400,{"error":"invalid_request"}
            except sqlite3.Error:
                code,data=503,{"error":"database_unavailable"}
            body=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
            self.send_response(code)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(body)
    HTTPServer(("127.0.0.1",args.port),Handler).serve_forever()

if __name__=="__main__":
    main()
