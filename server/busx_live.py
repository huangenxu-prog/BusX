"""Internal live snapshot adapter; callers must resolve verified direction first."""
from busx_backoff import Backoff
from busx_history import record
from http.client import HTTPException
import json
import math
import threading
import time
import urllib.request
import urllib.parse
from collections import OrderedDict

def fetch_detail(source_id):
    url="http://127.0.0.1:8787/v1/lines/detail?"+urllib.parse.urlencode(
        {"city_id":"044","line_id":source_id})
    with urllib.request.urlopen(url,timeout=6) as r:
        raw=r.read(4_000_001)
    if len(raw)>4_000_000: raise ValueError("oversize")
    return json.loads(raw)

class LiveCache:
    def __init__(self, getter=fetch_detail, clock=time.monotonic, wall=time.time, archive=None):
        self.archive=archive
        self.getter=getter
        self.backoff=Backoff(clock)
        self.clock=clock
        self.wall=wall
        self.lock=threading.Lock()
        self.entries=OrderedDict()
        self.inflight=set()
        self.slots=threading.BoundedSemaphore(2)
        self.retry={}
        self.ttl=15
        self.max_age=60
        self.capacity=128

    def _result(self, key, error=None):
        entry=self.entries.get(key)
        if entry:
            tick,stamp,buses=entry
            age=max(0,self.clock()-tick)
            if age<=self.max_age:
                status="stale" if error or age>=self.ttl else ("empty" if not buses else "fresh")
                return {"status":status,"vehicles":buses,"received_at":stamp,
                        "age_seconds":round(age,1),"arrivals":None,"error":error}
        return {"status":"unavailable","vehicles":None,"arrivals":None,"error":error}

    def get(self, source_id, expected_stops):
        # Include ordered upstream stop identity in the cache key, to prevent
        # reusing data after a route/direction mapping changes.
        key=(source_id,tuple(expected_stops))
        if not expected_stops:
            return {"status":"not_verified","vehicles":None,"arrivals":None}
        with self.lock:
            now=self.clock()
            if key in self.entries and now-self.entries[key][0]<self.ttl:
                return self._result(key)
            if self.backoff.active() or key in self.inflight or now<self.retry.get(key,0):
                return self._result(key,"refresh_pending")
            if not self.slots.acquire(blocking=False):
                return self._result(key,"busy")
            self.inflight.add(key)
        started=self.clock()
        try:
            d=self.getter(source_id)
            actual=tuple((str(s["order"]),str(s["sId"])) for s in d["stations"]
                         if str(s["order"])!="999")
            if str(d["line"]["lineId"])!=source_id or actual!=key[1]:
                with self.lock:
                    self.entries.pop(key,None)
                    self.retry[key]=self.clock()+10
                    if len(self.retry)>self.capacity:
                        self.retry.pop(next(iter(self.retry)))
                return {"status":"unavailable","vehicles":None,"arrivals":None,"error":"direction_changed"}
            if not isinstance(d["buses"],list): raise ValueError("invalid vehicles")
            buses=[]
            for v in d["buses"]:
                if not v.get("busId"): raise ValueError("missing vehicle id")
                order=int(v["order"])
                lat,lon=float(v["lat"]),float(v["lng"])
                if not (1<=order<=len(actual) and 29<=lat<=31 and 119<=lon<=122):
                    raise ValueError("invalid vehicle location")
                buses.append({"bus_id":str(v["busId"]),"order":order,"latitude":lat,"longitude":lon})
            stamp=int(self.wall())
            record(self.archive,'position',source_id,stamp,{'ordered_stops':actual},
                   {'vehicles':buses,'upstream_real_data':d.get('realData') is True})
            with self.lock:
                self.entries[key]=(self.clock(),stamp,buses)
                self.entries.move_to_end(key)
                self.retry.pop(key,None)
                while len(self.entries)>self.capacity:
                    self.entries.popitem(last=False)
                result=self._result(key)
                result["upstream_ms"]=round((self.clock()-started)*1000)
                return result
        except (HTTPException,OSError,AttributeError,ValueError,KeyError,TypeError,OverflowError) as exc:
            self.backoff.observe(exc)
            with self.lock:
                self.retry[key]=self.clock()+10
                if len(self.retry)>self.capacity:
                    self.retry.pop(next(iter(self.retry)))
                result=self._result(key,"upstream_unavailable")
                result["upstream_ms"]=round((self.clock()-started)*1000)
                return result
        finally:
            with self.lock:
                self.inflight.discard(key)
                self.slots.release()
