#!/usr/bin/env python3
"""Internal read-only BusX catalog API. No live claims from candidate mappings."""
import argparse
import re
import json
import sqlite3
import math
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from busx_fusion import distance
from busx_live import LiveCache
from busx_arrivals import ArrivalCache
import threading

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

def dispatch(c,path,q,live_cache=None,arrival_cache=None):
    limit=integer(q,"limit",50,1,100)
    offset=integer(q,"offset",0,0,100000)
    if path=="/v1/arrivals/batch":
        values=q.get("target",[])
        if not 1<=len(values)<=10:
            raise ValueError("target count")
        keys=[]
        for value in values:
            match=re.fullmatch(r"(2026[A-Za-z0-9_-]+),([1-9][0-9]{0,2})",value)
            if not match or int(match[2])>=999:
                raise ValueError("target")
            keys.append((match[1],int(match[2])))
        items=arrival_cache.batch(c,keys) if arrival_cache else [
            {"segment_id":sid,"position":pos,"status":"not_verified","arrivals":None} for sid,pos in keys]
        return 200,{"items":items}
    if path=="/v1/health":
        return 200,{"status":"ok","database":"staging","live_enabled":live_cache is not None,
            "arrival_enabled":arrival_cache is not None,
            "route_coverage":c.execute("SELECT COUNT(DISTINCT segment_id) FROM busx_route_stops").fetchone()[0]}
    # Older databases have no official retirement overlay.
    def eligible():
        exists=c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_retired_segments'").fetchone()
        return " AND s.id NOT IN (SELECT id FROM busx_retired_segments)" if exists else ""
    if path=="/v1/lines":
        active=eligible()
        return 200,{"items":rows(c,f"""SELECT l.id,l.official_id,l.name,l.status,
            (SELECT COUNT(*) FROM busx_segments s WHERE s.line_id=l.id{active}) AS segment_count
            FROM busx_lines l WHERE l.name LIKE ? ESCAPE '!'
            AND EXISTS(SELECT 1 FROM busx_segments s WHERE s.line_id=l.id{active})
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
        return 200,{"line":items[0],"segments":rows(c,f"""SELECT id,official_id,start_name,end_name,status
            FROM busx_segments s WHERE line_id=?{eligible()} ORDER BY id""",(lid,))}
    if len(parts)==4 and parts[:2]==["v1","segments"] and parts[3]=="arrivals":
        sid=parts[2]
        position=integer(q,"position",0,1,998)
        if not c.execute("SELECT 1 FROM busx_segments WHERE id=?",(sid,)).fetchone():
            return 404,{"error":"not_found"}
        if arrival_cache is None:
            return 200,{"status":"not_verified","arrivals":None}
        return 200,arrival_cache.get(c,sid,position)
    if len(parts)==4 and parts[:2]==["v1","segments"] and parts[3]=="live":
        sid=parts[2]
        if not c.execute("SELECT 1 FROM busx_segments WHERE id=?",(sid,)).fetchone():
            return 404,{"error":"not_found"}
        unavailable={"status":"not_verified","vehicles":None,"arrivals":None}
        if live_cache is None:
            return 200,unavailable
        # Require explicit verified mapping in both directions; candidates never qualify.
        mappings=rows(c,"""SELECT source_id,payload FROM busx_source_mapping
            WHERE entity_type='segment' AND busx_id=? AND source='chelaile'
            AND status='verified'""",(sid,))
        if len(mappings)!=1: return 200,unavailable
        source=mappings[0]["source_id"]
        if c.execute("""SELECT COUNT(*) FROM busx_source_mapping WHERE entity_type='segment'
            AND source='chelaile' AND source_id=? AND status='verified'""",(source,)).fetchone()[0]!=1:
            return 200,unavailable
        record=c.execute("""SELECT payload FROM verified_routes WHERE realtime_line_id=?
            AND status='verified'""",(source,)).fetchone()
        if not record: return 200,unavailable
        d=json.loads(record[0])
        if str(d["line"]["lineId"])!=source: return 200,unavailable
        expected=[(str(s["order"]),str(s["sId"])) for s in d["stations"] if str(s["order"])!="999"]
        if len(expected)<2 or [x[0] for x in expected]!=[str(i) for i in range(1,len(expected)+1)]:
            return 200,unavailable
        if mappings[0]["payload"]:
            approval=json.loads(mappings[0]["payload"])
            pos=approval.get("positions",[])
            if approval.get("scope")!="vehicle_direction_only" or expected!=[
                    (str(p["order"]),p["source_station_id"]) for p in pos]:
                return 200,unavailable
            static=[tuple(r) for r in c.execute("""SELECT position,station_id FROM busx_route_stops
                WHERE segment_id=? ORDER BY position""",(sid,))]
            if static!=[(p["order"],p["busx_station_id"]) for p in pos]:
                return 200,unavailable
        return 200,live_cache.get(source,expected)
    if len(parts)==3 and parts[:2]==["v1","segments"]:
        sid=parts[2]
        items=rows(c,"""SELECT id,official_id,line_id,start_name,end_name,status
            FROM busx_segments WHERE id=?""",(sid,))
        if not items: return 404,{"error":"not_found"}
        stops=rows(c,"""SELECT r.position,r.source,r.source_order,r.status,s.id AS station_id,
            s.name,s.latitude,s.longitude FROM busx_route_stops r JOIN busx_stations s
            ON s.id=r.station_id WHERE r.segment_id=? ORDER BY r.position""",(sid,))
        archived=c.execute("SELECT 1 FROM busx_segments s WHERE id=?"+eligible(),(sid,)).fetchone() is None
        return 200,{"segment":items[0],"official_retirement":archived,"stations":stops,"station_status":"static_candidate" if stops else "unavailable",
            "live":{"status":"not_verified","vehicles":None,"arrivals":None}}
    if len(parts)==4 and parts[:2]==["v1","stations"] and parts[3]=="routes":
        sid=parts[2]
        if not c.execute("SELECT 1 FROM busx_stations WHERE id=?",(sid,)).fetchone():
            return 404,{"error":"not_found"}
        return 200,{"items":rows(c,f"""SELECT r.position,r.segment_id,l.name,s.start_name,s.end_name,r.status
            FROM busx_route_stops r JOIN busx_segments s ON s.id=r.segment_id
            JOIN busx_lines l ON l.id=s.line_id WHERE r.station_id=?{eligible()}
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
    p.add_argument("--enable-live",action="store_true",help="enable verified directions only")
    args=p.parse_args()
    live_cache=LiveCache() if args.enable_live else None
    arrival_cache=ArrivalCache() if args.enable_live else None
    if live_cache is not None:
        arrival_cache.slots=live_cache.slots
        arrival_cache.backoff=live_cache.backoff
    with closing(open_db(args.db)) as c:
        dispatch(c,"/v1/health",{},live_cache,arrival_cache)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                u=urlsplit(self.path)
                if len(self.path)>4096: raise ValueError("request length")
                with closing(open_db(args.db)) as c:
                    code,data=dispatch(c,unquote(u.path),parse_qs(u.query,max_num_fields=20),live_cache,arrival_cache)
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
    class BoundedServer(ThreadingHTTPServer):
        daemon_threads=True
        def __init__(self,*args):
            self.slots=threading.BoundedSemaphore(8)
            super().__init__(*args)
        def process_request(self,request,address):
            if not self.slots.acquire(blocking=False):
                self.shutdown_request(request)
                return
            try:
                super().process_request(request,address)
            except BaseException:
                self.slots.release()
                raise
        def process_request_thread(self,request,address):
            try:
                request.settimeout(10)
                super().process_request_thread(request,address)
            finally:
                self.slots.release()
    BoundedServer(("127.0.0.1",args.port),Handler).serve_forever()

if __name__=="__main__":
    main()
