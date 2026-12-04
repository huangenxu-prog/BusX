#!/usr/bin/env python3
"""Bounded discovery against the configured personal-test endpoint.
No completeness claim; do not persist live vehicles or ETAs.
"""
import json, pathlib, time, urllib.request, urllib.parse, plistlib
root = pathlib.Path(__file__).resolve().parents[1]
base = plistlib.loads((root/"BusX/SampleEndpoint.plist").read_bytes())["endpoint"]
out = root/"BusX/TransitSeed.json"
state = {"routes": {}, "updated": {}, "directory": [], "directoryUpdated": 0}
if out.exists():
    try:
        state = json.loads(out.read_text())
    except Exception:
        pass
seeds = {"60":"57597861532","61":"57597861536","63":"57597861540","101":"57597861866","D1001":"0575169646716"}
directory = {x["lineId"]: x for x in state["directory"] if x.get("lineId")}
def get(path, **params):
    params["city_id"] = "044"
    time.sleep(1.2)
    req = urllib.request.Request(base+path+"?"+urllib.parse.urlencode(params),headers={"Accept":"application/json","User-Agent":"BusX-private-sample-prewarm/1"})
    with urllib.request.urlopen(req,timeout=12) as response:
        return json.loads(response.read(4_000_000))
def save():
    state["directory"] = sorted(directory.values(),key=lambda x:x["name"])
    out.write_text(json.dumps(state,ensure_ascii=False,separators=(",",":")))
def static(d):
    if not d.get("line") or not d.get("stations"): raise ValueError("empty detail")
    return {"line": d["line"], "stations": d["stations"], "reverseDirection": d.get("reverseDirection")}
for name, lid in seeds.items():
    if time.time()-state["updated"].get(name,0)<86400: continue
    try:
        raw = get("/v1/lines/detail",line_id=lid)
        rows = [static(raw)]
        reverse = (raw.get("reverseDirection") or {}).get("lineId")
        if reverse and reverse != lid: rows.append(static(get("/v1/lines/detail",line_id=reverse)))
        state["routes"][name] = rows
        state["updated"][name] = time.time()
        dirs = [{"direction":r["line"].get("direction",i),"lineId":r["line"]["lineId"],"startSn":r["line"].get("startSn") or "","endSn":r["line"].get("endSn") or ""} for i,r in enumerate(rows)]
        directory[lid]={"name":name,"lineId":lid,"isSubway":False,"directions":dirs}
        print("STATIC", name, len(rows), flush=True)
    except Exception as e: print("STATIC_UNAVAILABLE",name,str(e)[:120],flush=True)
    save()
if time.time()-state["directoryUpdated"]>86400:
    successes=0
    for term in ["路","0","1","2","3","4","5","6","7","8","9","D","B"]:
        try:
            result=get("/v1/search/more",keyword=term,type="1")
            lines=[x for x in result.get("lines",[]) if not x.get("isSubway") and x.get("lineId") and x.get("name")]
            for row in lines:
                old=directory.get(row["lineId"])
                if not old or len(row.get("directions") or [])>=len(old.get("directions") or []): directory[row["lineId"]]=row
            successes+=1
            print("DIRECTORY_QUERY",term,len(lines),"unique",len(directory),flush=True)
        except Exception as e:
            print("DIRECTORY_UNAVAILABLE",term,str(e)[:120],flush=True)
            if "429" in str(e): break
        save()
    if successes==13: state["directoryUpdated"]=time.time()
save()
print("DIRECTORY_COVERAGE_UNVERIFIED",len(directory),"STATIC_ROUTES",len(state["routes"]),flush=True)
