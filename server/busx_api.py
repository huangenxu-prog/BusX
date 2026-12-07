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
from busx_fusion import distance, norm
from busx_detail import validate
from decimal import Decimal, InvalidOperation
from busx_live import LiveCache
from busx_arrivals import ArrivalCache
from busx_history import HistoryArchive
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

def table_exists(c,name):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone())

def clock_value(value, official=False):
    if not isinstance(value,str): return None
    raw=value.strip()
    if official:
        m=re.fullmatch(r"(?:\d{4}-\d{2}-\d{2}[ T])?([0-2]\d:[0-5]\d)(?::[0-5]\d)?",raw)
    else:
        m=re.fullmatch(r"([0-2]\d:[0-5]\d)(?::[0-5]\d)?",raw)
    if not m or int(m[1][:2])>23 or (official and m[1]=="00:00"): return None
    return m[1]

def fare_value(value):
    if value is None or isinstance(value,bool): return None
    raw=str(value).strip().removesuffix("元").strip()
    if not re.fullmatch(r"(?:\d+(?:\.\d+)?|\.\d+)",raw): return None
    try:
        n=Decimal(raw)
        if not n.is_finite() or not 0<=n<999: return None
        return format(n.normalize(),"f")
    except InvalidOperation:
        return None

def operating_metadata(c,sid):
    """Snapshot evidence only, never infer an operating direction from line_type."""
    out={"first_time":None,"last_time":None,"fare":None,"direction":None,
         "operating_sources":{},"source_reverse_id":None}
    segment=c.execute("SELECT official_id,start_name,end_name FROM busx_segments WHERE id=?",(sid,)).fetchone()
    if not segment: return out
    if table_exists(c,"busx_retired_segments") and c.execute("SELECT 1 FROM busx_retired_segments WHERE id=?",(sid,)).fetchone():
        return out
    oid,start,end=segment
    actual=list(c.execute("""SELECT r.position,r.station_id,s.name FROM busx_route_stops r
        JOIN busx_stations s ON s.id=r.station_id WHERE r.segment_id=? ORDER BY r.position""",(sid,)))
    if len(actual)<2 or [r[0] for r in actual]!=list(range(1,len(actual)+1)) or norm(actual[0][2])!=norm(start) or norm(actual[-1][2])!=norm(end):
        return out
    if table_exists(c,"busx_govern_history"):
        row=c.execute("""SELECT evidence FROM busx_govern_history WHERE segment_id=?
            ORDER BY event DESC LIMIT 1""",(sid,)).fetchone()
        if row:
            try:
                ev=json.loads(row[0])
                ids=ev.get("source_ids",[])
                if ev.get("decision") in ("recover","confirmed") and len(ids)==1 and ev.get("stations")==[r[1] for r in actual]:
                    raw=c.execute("SELECT payload FROM verified_routes WHERE realtime_line_id=?",(ids[0],)).fetchone()
                    if raw:
                        d=validate(ids[0],json.loads(raw[0]))
                        line=d["line"]
                        if (not any(str(s["order"])=="999" for s in d["stations"])
                            and [norm(s["sn"]) for s in d["stations"]]==[norm(r[2]) for r in actual]):
                            for key,val in [("first_time",clock_value(line.get("firstTime"))),
                                            ("last_time",clock_value(line.get("lastTime"))),
                                            ("fare",fare_value(line.get("price")))]:
                                if val is not None:
                                    out[key]=val
                                    out["operating_sources"][key]="matched_source_snapshot"
                            direction=line.get("direction")
                            if str(direction) in ("0","1","2"):
                                out["direction"]=int(direction)
                                out["operating_sources"]["direction"]="matched_source_snapshot"
                            reverse=d.get("reverseDirection")
                            if isinstance(reverse,dict) and reverse.get("lineId") and str(reverse["lineId"])!=ids[0]:
                                out["source_reverse_id"]=str(reverse["lineId"])
                            out["matched_source_id"]=ids[0]
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                pass
    # An official record is fallback evidence only when the actual direction
    # matches exactly one endpoint-labelled field. Do not infer from type.
    if norm(start)!=norm(end) and table_exists(c,"official_lines"):
        target=norm(start)+"-"+norm(end)
        values={k:[] for k in ("first_time","last_time","fare")}
        for raw, in c.execute("SELECT payload FROM official_lines WHERE segment_id=?",(oid,)):
            try:
                r=json.loads(raw)
                prefixes=[p for p in ("up","down") if norm(r.get("line_"+p))==target]
                if len(prefixes)!=1: continue
                p=prefixes[0]
                values["first_time"].append(clock_value(r.get(p+"_start_time"),True))
                values["last_time"].append(clock_value(r.get(p+"_end_time"),True))
                values["fare"].append(fare_value(r.get("fares")))
            except (ValueError,TypeError,AttributeError):
                continue
        for key,v in values.items():
            if out[key] is None and v and None not in v and len(set(v))==1:
                out[key]=v[0]
                out["operating_sources"][key]="official_endpoint_snapshot"
    return out

def enrich_segments(c,segments):
    metadata={s["id"]:operating_metadata(c,s["id"]) for s in segments}
    for s in segments:
        m=metadata[s["id"]]
        reverse=[t["id"] for t in segments if t["id"]!=s["id"]
            and m.get("source_reverse_id") and metadata[t["id"]].get("matched_source_id")==m["source_reverse_id"]
            and metadata[t["id"]].get("source_reverse_id")==m.get("matched_source_id")
            and norm(s["start_name"])!=norm(s["end_name"])
            and norm(t["start_name"])==norm(s["end_name"]) and norm(t["end_name"])==norm(s["start_name"])]
        s.update({k:v for k,v in m.items() if k not in ("source_reverse_id","matched_source_id")})
        s["legacy_source_id"]=m.get("matched_source_id")
        s["station_count"]=c.execute("SELECT COUNT(*) FROM busx_route_stops WHERE segment_id=?",(s["id"],)).fetchone()[0]
        s["reverse_segment_id"]=reverse[0] if len(reverse)==1 else None
        s["operating_status"]="snapshot_only" if m["operating_sources"] else "unknown"
    return segments

def dispatch(c,path,q,live_cache=None,arrival_cache=None):
    limit=integer(q,"limit",50,1,100)
    offset=integer(q,"offset",0,0,100000)
    if path=="/v1/segments/resolve":
        source=q.get("source_id",[""])[0]
        if not source or len(source)>120: raise ValueError("source_id")
        matches=[]
        if table_exists(c,"busx_govern_history"):
            for sid, in c.execute("""SELECT h.segment_id FROM busx_govern_history h
                WHERE h.event=(SELECT MAX(x.event) FROM busx_govern_history x WHERE x.segment_id=h.segment_id)
                AND h.decision IN ('recover','confirmed') AND EXISTS
                (SELECT 1 FROM json_each(h.evidence,'$.source_ids') WHERE value=?)""",(source,)):
                if operating_metadata(c,sid).get("matched_source_id")==source:
                    matches.append(sid)
        return (200,{"segment_id":matches[0]}) if len(matches)==1 else (404,{"error":"unresolved_source_id"})
    if path=="/v1/arrivals/batch":
        values=q.get("target",[])
        if not 1<=len(values)<=10:
            raise ValueError("target count")
        keys=[]
        for value in values:
            match=re.fullmatch(r"(2026[A-Za-z0-9_-]+),([1-9][0-9]{0,2})(?:,(2026[A-Za-z0-9_-]+))?",value)
            if not match or int(match[2])>=999:
                raise ValueError("target")
            keys.append((match[1],int(match[2]),match[3]))
        c.execute("SAVEPOINT guarded_batch")
        try:
            accepted=[]
            for sid,pos,station in keys:
                if station is None or c.execute("""SELECT 1 FROM busx_route_stops
                    WHERE segment_id=? AND position=? AND station_id=?""",(sid,pos,station)).fetchone():
                    accepted.append((sid,pos))
            answers=arrival_cache.batch(c,accepted) if arrival_cache and accepted else [
                {"segment_id":sid,"position":pos,"status":"not_verified","arrivals":None} for sid,pos in accepted]
            it=iter(answers)
            items=[]
            for sid,pos,station in keys:
                if station is not None and not c.execute("""SELECT 1 FROM busx_route_stops
                    WHERE segment_id=? AND position=? AND station_id=?""",(sid,pos,station)).fetchone():
                    item={"segment_id":sid,"position":pos,"status":"target_changed","arrivals":None}
                else:
                    item=next(it)
                if station is not None: item["station_id"]=station
                items.append(item)
        finally:
            c.execute("RELEASE guarded_batch")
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
        items=rows(c,f"""SELECT l.id,l.official_id,l.name,l.status,
            (SELECT COUNT(*) FROM busx_segments s WHERE s.line_id=l.id{active}) AS segment_count
            FROM busx_lines l WHERE l.name LIKE ? ESCAPE '!'
            AND EXISTS(SELECT 1 FROM busx_segments s WHERE s.line_id=l.id{active})
            ORDER BY l.name,l.id LIMIT ? OFFSET ?""",(search_term(q),limit,offset))
        if q.get("include_segments",["0"])[0]=="1":
            for line in items:
                line["segments"]=rows(c,f"""SELECT s.id,s.line_id,s.start_name,s.end_name,
                    (SELECT COUNT(*) FROM busx_route_stops r WHERE r.segment_id=s.id) AS station_count
                    FROM busx_segments s WHERE s.line_id=?{active} ORDER BY s.id""",(line["id"],))
        return 200,{"items":items,"catalog_status":"candidate"}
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
        segments=rows(c,f"""SELECT id,official_id,start_name,end_name,status
            FROM busx_segments s WHERE line_id=?{eligible()} ORDER BY id""",(lid,))
        return 200,{"line":items[0],"segments":enrich_segments(c,segments)}
    if len(parts)==4 and parts[:2]==["v1","segments"] and parts[3]=="arrivals":
        sid=parts[2]
        position=integer(q,"position",0,1,998)
        if not c.execute("SELECT 1 FROM busx_segments WHERE id=?",(sid,)).fetchone():
            return 404,{"error":"not_found"}
        station=q.get("station_id",[None])[0]
        if station is not None and not re.fullmatch(r"2026[A-Za-z0-9_-]+",station):
            raise ValueError("station_id")
        c.execute("SAVEPOINT guarded_arrival")
        try:
            if station is not None and not c.execute("""SELECT 1 FROM busx_route_stops
                WHERE segment_id=? AND position=? AND station_id=?""",(sid,position,station)).fetchone():
                result={"status":"target_changed","arrivals":None}
            else:
                result=arrival_cache.get(c,sid,position) if arrival_cache else {"status":"not_verified","arrivals":None}
            if station is not None:
                result={**result,"segment_id":sid,"position":position,"station_id":station}
        finally:
            c.execute("RELEASE guarded_arrival")
        return 200,result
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
        if not archived:
            peers=rows(c,f"""SELECT id,official_id,line_id,start_name,end_name,status
                FROM busx_segments s WHERE line_id=?{eligible()} ORDER BY id""",(items[0]["line_id"],))
            items[0]=next((x for x in enrich_segments(c,peers) if x["id"]==sid),items[0])
        name=c.execute("SELECT name FROM busx_lines WHERE id=?",(items[0]["line_id"],)).fetchone()
        items[0]["line_name"]=name[0] if name else None
        return 200,{"segment":items[0],"official_retirement":archived,"stations":stops,"station_status":"static_candidate" if stops else "unavailable",
            "live":{"status":"not_verified","vehicles":None,"arrivals":None}}
    if len(parts)==4 and parts[:2]==["v1","stations"] and parts[3]=="routes":
        sid=parts[2]
        if not c.execute("SELECT 1 FROM busx_stations WHERE id=?",(sid,)).fetchone():
            return 404,{"error":"not_found"}
        routes=rows(c,f"""SELECT r.position,r.segment_id,s.line_id,l.name,s.start_name,s.end_name,r.status
            FROM busx_route_stops r JOIN busx_segments s ON s.id=r.segment_id
            JOIN busx_lines l ON l.id=s.line_id WHERE r.station_id=?{eligible()}
            ORDER BY l.name,r.segment_id,r.position LIMIT ? OFFSET ?""",(sid,limit,offset))
        metadata={}
        for r in routes:
            key=r["segment_id"]
            if key not in metadata: metadata[key]=operating_metadata(c,key)
            m=metadata[key]
            r.update({k:v for k,v in m.items() if k not in ("source_reverse_id","matched_source_id")})
            r["operating_status"]="snapshot_only" if m["operating_sources"] else "unknown"
        station=rows(c,"SELECT id,name,latitude,longitude FROM busx_stations WHERE id=?",(sid,))[0]
        return 200,{"items":routes,"station":station,"coverage":"partial_static_candidates","live_enabled":False}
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
    p.add_argument('--history-db',type=Path,help='opt-in independent archive; operator must authorize storage')
    args=p.parse_args()
    archive=None
    if args.history_db:
        catalogue=Path(args.db).resolve(strict=True)
        history=args.history_db.resolve()
        if not args.enable_live or history==catalogue or (history.exists() and history.samefile(catalogue)):
            p.error('history requires enabled live and separate database')
        archive=HistoryArchive(history)
    live_cache=LiveCache(archive=archive) if args.enable_live else None
    arrival_cache=ArrivalCache(archive=archive) if args.enable_live else None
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
