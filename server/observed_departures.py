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
    segments=collections.defaultdict(set)
    for r in rows("lines_clean.json"):
        lid=str(r.get("line_id"))
        names[route_name(r.get("line_name"))].add(lid)
        for key in ("line_up","line_down"):
            pair=norm(r.get(key)).split("-")
            if len(pair)==2 and all(pair):
                routes[lid].add(tuple(pair))
                segments[lid,str(r.get("id"))].add(tuple(pair))
    groups=collections.defaultdict(list)
    for r in rows("relations_clean.json"):
        lid=str(r.get("line_id")); seg=str(r.get("segmentid"))
        if not r.get("station_dual_order") or not r.get("station_name"): continue
        try: n=int(r["station_number"])
        except (ValueError,TypeError,KeyError): continue
        groups[lid,seg,str(r.get("line_type"))].append((n,norm(r["station_name"]),str(r["station_dual_order"])))
    paths=collections.defaultdict(set)
    origins=collections.defaultdict(set)
    for (lid,seg,typ),rs in groups.items():
        rs=sorted(set(rs))
        if len(rs)<2:continue
        first=[r for r in rs if r[0]==rs[0][0]]
        last=[r for r in rs if r[0]==rs[-1][0]]
        if len(first)!=1 or len(last)!=1:continue
        path=tuple((name,sid) for _,name,sid in rs)
        if len({r[0] for r in rs})==len(rs):paths[lid].add(path)
        for origin,dest in segments.get((lid,seg),set()) or routes[lid]:
            if same_stop(first[0][1],origin) and same_stop(last[0][1],dest):
                origins[lid].add((origin,dest,first[0][2]))
    for lid,ps in paths.items():
        for p in ps:
            if any(same_stop(p[0][0],o) and same_stop(p[-1][0],d) for o,d in routes[lid]):
                origins[lid].add((p[0][0],p[-1][0],p[0][1]))
    return names,paths,origins
NAMES,PATHS,ORIGINS=index()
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
    candidates=set()
    for official in NAMES.get(route_name(name),()):
        for o,d,sid in ORIGINS.get(official,()):
            if same_stop(o,origin) and same_stop(d,destination):
                candidates.add((official,sid))
    active=[]
    with sqlite3.connect("file:"+str(ROOT/"city_events.db")+"?mode=ro",uri=True,timeout=3) as db:
        for official,sid in sorted(candidates):
            records=db.execute("""SELECT event_time,direction FROM events
              WHERE line_id=? AND station=? AND event_type='2'
              AND event_time>=? AND event_time<? ORDER BY event_time""",
              (official,sid,str(day-dt.timedelta(days=14)),str(day))).fetchall()
            if not records:continue
            # A shared active origin serving different destinations remains ambiguous.
            if any(other==sid and not same_stop(d,destination)
                   for _,d,other in ORIGINS[official]):continue
            if any(any(t==sid and not same_stop(n,origin) for n,t in p[1:]) for p in PATHS[official]):continue
            dirs={str(d) for _,d in records}
            if len(dirs)!=1 or not dirs.issubset({"1","2"}):continue
            active.append((official,sid,records))
    if len(active)!=1:return None
    official,sid,records=active[0]
    days=collections.defaultdict(set)
    for t,_ in records:
        try: stamp=dt.datetime.fromisoformat(t)
        except (ValueError,TypeError):continue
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
                status=200;data={"ready":True,"route_names":len(NAMES),"route_paths":sum(map(len,PATHS.values())),"origin_candidates":sum(map(len,ORIGINS.values()))}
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
    print("Indexed",len(NAMES),"route names",sum(map(len,PATHS.values())),"paths",flush=True)
    ThreadingHTTPServer(("127.0.0.1",8791),Handler).serve_forever()
