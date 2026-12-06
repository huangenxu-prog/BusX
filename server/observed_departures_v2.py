#!/usr/bin/env python3
"""Read-only observed departures. Route-name and endpoint match; never infer missing times."""
import collections, datetime as dt, functools, json, os, re, sqlite3, time, unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode
from urllib.request import urlopen

ROOT = Path(os.environ.get("BUSX_DATA", "/opt/busx-data"))
def norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s or "")))
def same_stop(a,b):
    # Slash-separated official aliases, never arbitrary substring matching.
    def aliases(v):
        return {x for x in norm(v).split("/") if x}
    return bool(aliases(a)&aliases(b))
def route_name(s):
    return norm(s).removesuffix("路")
def rows(name):
    v=json.loads((ROOT/name).read_text())
    if not isinstance(v,list): raise ValueError(name+" must contain a list")
    return v
def index():
    names=collections.defaultdict(set)
    routes=collections.defaultdict(set)
    stops=collections.defaultdict(lambda:collections.defaultdict(set))
    for r in rows("lines_clean.json"):
        lid=str(r.get("line_id"))
        names[route_name(r.get("line_name"))].add(lid)
        for k in ("line_up","line_down"):
            pair=norm(r.get(k)).split("-")
            if len(pair)==2 and all(pair):routes[lid].add(tuple(pair))
    for r in rows("relations_clean.json"):
        sid=r.get("station_dual_order")
        if sid is not None and r.get("station_name"):
            stops[str(r.get("line_id"))][str(sid)].add(norm(r["station_name"]))
    return names,routes,stops
NAMES,ROUTES,STOPS=index()
def endpoint_match(a,b):
    if same_stop(a,b):return True
    # Only strip compass suffixes, never arbitrary place descriptions.
    def forms(v):
        return {re.sub(r"\\([东西南北]\\)$","",x) for x in norm(v).split("/") if x}
    return bool(forms(a)&forms(b))
def matching_ids(lid,name):
    return {sid for sid,aliases in STOPS[lid].items() if any(endpoint_match(a,name) for a in aliases)}
def evidence(db,official,origin,dest,day):
    starts=matching_ids(official,origin);ends=matching_ids(official,dest)
    if not starts or not ends:return set()
    boundaries=set()
    for o,d in ROUTES[official]:
        boundaries.update(matching_ids(official,o))
        boundaries.update(matching_ids(official,d))
    # A vehicle identifier is not assumed globally unique. Conflicting starts
    # or simultaneous different stops invalidate that candidate journey.
    journeys=collections.defaultdict(list)
    for t,s,v,d,k in db.execute("""SELECT event_time,station,vehicle,direction,event_type
          FROM events WHERE line_id=? AND event_time>=? AND event_time<?
          ORDER BY event_time""",(official,str(day-dt.timedelta(days=14)),str(day))):
        if not v or not str(v).strip() or str(d) not in ("1","2"):continue
        try: stamp=dt.datetime.fromisoformat(t)
        except (ValueError,TypeError):continue
        journeys[str(v),str(d),stamp.date()].append((stamp,str(s),str(k)))
    result=set()
    for es in journeys.values():
        es=sorted(set(es))
        candidate=None
        last=None
        visited=set()
        for stamp,sid,k in es:
            if last and stamp==last[0] and sid!=last[1]:
                candidate=None;visited=set()
            last=(stamp,sid)
            if candidate and stamp-candidate[0]>dt.timedelta(hours=4):
                candidate=None;visited=set()
            if candidate and sid in ends and sid!=candidate[1]:
                if k=="1" and len(visited-{candidate[1],sid})>=2:
                    result.add(candidate[0])
                candidate=None;visited=set()
            elif candidate and sid in boundaries and sid not in starts:
                # A competing terminal might be a through stop: defer
                # classification to a later query rather than assign it.
                candidate=None;visited=set()
            if sid in starts and k=="2":
                candidate=(stamp,sid);visited={sid}
            elif candidate:
                visited.add(sid)
    return result
def kind(day): return "weekend" if day.weekday()>=5 else "weekday"
@functools.lru_cache(maxsize=512)
def detail(lid,bucket):
    q=urlencode({"city_id":"044","line_id":lid})
    with urlopen("http://127.0.0.1:8787/v1/lines/detail?"+q,timeout=10) as r:
        d=json.load(r)
    line=d.get("line") or {}
    if str(line.get("lineId"))!=lid: return None
    st=sorted(d.get("stations") or [],key=lambda x:int(x["order"]))
    if len(st)<2: return None
    return line,tuple(norm(x["sn"]) for x in st),st[0]["sn"]
def reference(lid,day):
    info=detail(lid,int(time.time())//3600)
    if not info:return None
    line,seq,origin=info
    name=line.get("name"); destination=line.get("endSn")
    if not name or not destination or not same_stop(destination,seq[-1]):return None
    ids=set(NAMES.get(route_name(name),()))
    # Official family IDs may aggregate lettered branches, e.g. 61A.
    root=re.sub(r"[A-Z]+$","",route_name(name),flags=re.I)
    if root!=route_name(name):ids.update(NAMES.get(root,()))
    days=collections.defaultdict(set)
    with sqlite3.connect("file:"+str(ROOT/"city_events.db")+"?mode=ro",uri=True,timeout=10) as db:
        for official in ids:
            if not any(endpoint_match(o,origin) and endpoint_match(d,destination)
                       for o,d in ROUTES[official]):continue
            for stamp in evidence(db,official,origin,destination,day):
                days[stamp.date()].add(stamp.strftime("%H:%M"))
    if not days:return None
    preferred=[d for d in days if kind(d)==kind(day)]
    sample=max(preferred or list(days))
    return dict(line_id=lid,name=name,origin=origin,destination=destination,
      service_date=str(day),day_type=kind(sample),sample_dates=[str(sample)],
      departures=sorted(days[sample]),source="shaoxing_observed_departures")
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status=404; data={"error":"no verified reference"}
        try:
            u=urlsplit(self.path)
            m=re.fullmatch(r"/v1/departure-references/([A-Za-z0-9_.-]{1,128})",u.path)
            if u.path=="/health":
                status=200;data={"ready":True,"route_names":len(NAMES),"route_pairs":sum(map(len,ROUTES.values()))}
            elif m:
                day=dt.date.fromisoformat(parse_qs(u.query)["date"][0])
                value=reference(m[1],day)
                if value:status=200;data=value
        except Exception as e:
            print(type(e).__name__,str(e)[:200],flush=True)
            status=503;data={"error":"reference unavailable"}
        body=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
if __name__=="__main__":
    print("Indexed",len(NAMES),"route names",sum(map(len,ROUTES.values())),"endpoint pairs",flush=True)
    ThreadingHTTPServer(("127.0.0.1",8791),Handler).serve_forever()
