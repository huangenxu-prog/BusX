"""Target-stop ETA adapter. No calculated or fabricated arrival predictions."""
from concurrent.futures import ThreadPoolExecutor
from busx_backoff import Backoff
from busx_history import record
from http.client import HTTPException
import json
import math
import time
import threading
from collections import OrderedDict
import urllib.request
import urllib.parse
from busx_detail import norm
from busx_fusion import physical_id, point

def resolve_target(c, segment, position):
    records=c.execute("""SELECT source_id,payload FROM busx_source_mapping
        WHERE entity_type='segment' AND busx_id=? AND source='chelaile'
        AND status='verified'""",(segment,)).fetchall()
    if len(records)!=1: return None
    source,payload=records[0]
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_stop_recheck'").fetchone() and c.execute(
            "SELECT 1 FROM busx_stop_recheck WHERE source_id=? AND position=?",(source,position)).fetchone():
        return None
    if c.execute("""SELECT COUNT(*) FROM busx_source_mapping
        WHERE entity_type='segment' AND source='chelaile' AND source_id=?
        AND status='verified'""",(source,)).fetchone()[0]!=1: return None
    snapshot=c.execute("SELECT payload FROM verified_routes WHERE realtime_line_id=? AND status='verified'",(source,)).fetchone()
    if not snapshot: return None
    approval=json.loads(payload or "{}")
    if approval.get("scope")!="vehicle_direction_only": return None
    positions=[p for p in approval.get("positions",[]) if p["order"]==position]
    if len(positions)!=1: return None
    p=positions[0]
    # Coordinate proximity alone does not establish a physically verified stop.
    if p.get("coordinate_status")!="within_30m": return None
    route=json.loads(snapshot[0])
    if str(route["line"]["lineId"])!=source: return None
    expected=[(str(s["order"]),str(s["sId"])) for s in route["stations"] if str(s["order"])!="999"]
    approved=[(str(x["order"]),str(x["source_station_id"])) for x in approval["positions"]]
    if expected!=approved: return None
    row=c.execute("SELECT station_id FROM busx_route_stops WHERE segment_id=? AND position=?",(segment,position)).fetchone()
    if not row or row[0]!=p["busx_station_id"]: return None
    master=c.execute("""SELECT official_id,latitude,longitude,name FROM busx_stations WHERE id=?""",
                     (p["busx_station_id"],)).fetchall()
    if len(master)!=1 or master[0][0]!=p.get("official_station_id"): return None
    try:
        current_coordinate=[float(v) for v in master[0][1:3]]
    except (TypeError,ValueError):
        return None
    if current_coordinate!=p.get("official_coordinate"): return None
    by_order=[s for s in route["stations"] if str(s["order"])==str(position)]
    if len(by_order)!=1 or norm(by_order[0].get("sn"))!=norm(master[0][3]): return None
    physical=physical_id(by_order[0])
    if "physical_station_id" in p and (not physical or physical!=p["physical_station_id"]): return None
    actual_source=point(by_order[0],"wgsLat","wgsLng")
    if not actual_source or list(actual_source)!=p.get("source_coordinate"): return None
    # New approvals use physicalStId; sId is retained only for the request.
    # Legacy approvals remain readable, but only where no new physical mapping
    # has superseded or conflicted with the original identity.
    a,b=p["busx_station_id"],physical
    def mapped(kind, source_id):
        if not source_id: return False
        rows=c.execute("""SELECT busx_id,source_id FROM busx_source_mapping
            WHERE entity_type=? AND source='chelaile' AND status='verified'
            AND (busx_id=? OR source_id=?)""",(kind,a,source_id)).fetchall()
        return len(rows)==1 and tuple(rows[0])==(a,source_id)
    if not mapped("station_physical",b):
        if "physical_station_id" in p: return None
        if c.execute("""SELECT 1 FROM busx_source_mapping WHERE entity_type='station_physical'
            AND source='chelaile' AND status='verified' AND (busx_id=? OR source_id=?)""",(a,b)).fetchone(): return None
        if not mapped("station",p["source_station_id"]): return None
    if not p.get("source_coordinate"): return None
    lat,lon=p["source_coordinate"]
    if not (29<=lat<=31 and 119<=lon<=122): return None
    return {"city_id":"044","line_id":source,"target_order":position,
            "station_id":p["source_station_id"],"lat":lat,"lng":lon}

def fetch_target(target):
    url="http://127.0.0.1:8787/v1/lines/realtime?"+urllib.parse.urlencode(target)
    with urllib.request.urlopen(url,timeout=6) as response:
        raw=response.read(4_000_001)
    if len(raw)>4_000_000: raise ValueError("response too large")
    return json.loads(raw)

def parse_arrivals(target,data,now=None):
    now=time.time() if now is None else now
    if str(data["line"]["lineId"])!=target["line_id"] or str(data["targetOrder"])!=str(target["target_order"]):
        raise ValueError("target mismatch")
    if data.get("targetStationId") is not None and str(data["targetStationId"])!=target["station_id"]:
        raise ValueError("station mismatch")
    if data.get("realData") is not True:
        return {"status":"unavailable","arrivals":None}
    buses=data["buses"]
    if not isinstance(buses,list): raise ValueError("invalid buses")
    arrivals=[]
    for b in buses:
        e=b.get("eta")
        if not isinstance(e,dict): continue
        try:
            stamp=float(e["arrivalTime"])/1000
            seconds=float(e["travelTime"])
        except (KeyError,TypeError,ValueError,OverflowError): continue
        if not (math.isfinite(stamp) and math.isfinite(seconds) and
                now<=stamp<=now+7200 and 0<=seconds<=7200 and abs(stamp-now-seconds)<=120):
            continue
        arrivals.append({"bus_id":str(b.get("busId") or ""),"arrival_epoch":stamp,
                         "travel_seconds":seconds})
    arrivals.sort(key=lambda a:a["arrival_epoch"])
    return {"status":"predicted" if arrivals else ("no_prediction" if buses else "empty"),
            "received_at":int(now),"arrivals":arrivals}

def query(c,segment,position,getter=fetch_target):
    target=resolve_target(c,segment,position)
    if target is None: return {"status":"not_verified","arrivals":None}
    try: return parse_arrivals(target,getter(target))
    except (HTTPException,OSError,AttributeError,ValueError,TypeError,KeyError,OverflowError):
        return {"status":"unavailable","arrivals":None}

class ArrivalCache:
    """Bounded cache for one verified direction and target occurrence."""
    def __init__(self,getter=fetch_target,clock=time.monotonic,wall=time.time,archive=None):
        self.archive=archive
        self.getter=getter
        self.backoff=Backoff(clock)
        self.clock=clock
        self.wall=wall
        self.lock=threading.Lock()
        self.entries=OrderedDict()
        self.inflight=set()
        self.slots=threading.BoundedSemaphore(2)
        self.retry=OrderedDict()
        self.batch_slot=threading.BoundedSemaphore(1)

    def get(self,c,segment,position):
        return self.get_target(resolve_target(c,segment,position))

    def batch(self,c,keys):
        if not self.batch_slot.acquire(blocking=False):
            return [{"segment_id":s,"position":p,"status":"refresh_pending","arrivals":None} for s,p in keys]
        try:
            unique=list(dict.fromkeys(keys))
            c.execute("SAVEPOINT batch_targets")
            try:
                targets=[resolve_target(c,*key) for key in unique]
            finally:
                c.execute("RELEASE batch_targets")
            with ThreadPoolExecutor(max_workers=2) as workers:
                results=dict(zip(unique,workers.map(self.get_target,targets)))
            return [{"segment_id":s,"position":p,**results[s,p]} for s,p in keys]
        finally:
            self.batch_slot.release()

    def get_target(self,target):
        if target is None:
            return {"status":"not_verified","arrivals":None}
        key=tuple(sorted(target.items()))
        with self.lock:
            now=self.clock()
            cached=self.entries.get(key)
            if cached and now-cached[0]<15:
                data=cached[1]
                if all(a["arrival_epoch"]>=self.wall() for a in data["arrivals"]):
                    return data
            if self.backoff.active() or key in self.inflight or now<self.retry.get(key,0) or not self.slots.acquire(blocking=False):
                return {"status":"refresh_pending","arrivals":None}
            self.inflight.add(key)
        try:
            data=parse_arrivals(target,self.getter(target),now=self.wall())
            if data['arrivals'] is not None:
                record(self.archive,'prediction',target['line_id'],data['received_at'],target,data)
            with self.lock:
                if data["arrivals"] is not None:
                    self.entries[key]=(self.clock(),data)
                    self.entries.move_to_end(key)
                    while len(self.entries)>128: self.entries.popitem(last=False)
                else:
                    self.entries.pop(key,None)
                    self.retry[key]=self.clock()+10
                    while len(self.retry)>128: self.retry.popitem(last=False)
            return data
        except (HTTPException,OSError,AttributeError,ValueError,KeyError,TypeError,OverflowError) as exc:
            self.backoff.observe(exc)
            with self.lock:
                self.entries.pop(key,None)
                self.retry[key]=self.clock()+10
                while len(self.retry)>128: self.retry.popitem(last=False)
            return {"status":"unavailable","arrivals":None}
        finally:
            with self.lock:
                self.inflight.discard(key)
                self.slots.release()
