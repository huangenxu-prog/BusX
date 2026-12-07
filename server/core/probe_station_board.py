"""Read-only public gateway diagnosis for the operator's station board."""
import json
import urllib.parse
import urllib.request
import urllib.error

BASE="https://8.153.96.190/busx/v1/"
def get(path,params=()):
    url=BASE+path+"?"+urllib.parse.urlencode(params,doseq=True)
    try:
        with urllib.request.urlopen(url,timeout=25) as r:
            data=json.load(r)
            return data
    except urllib.error.HTTPError as e:
        print("HTTP_ERROR",path,e.code,flush=True)
        raise

def emit(tag,body):
    print(tag,json.dumps(body,ensure_ascii=False,separators=(",",":")),flush=True)

def main():
    emit("HEALTH",get("health"))
    stations=get("stations",[("q","平水开发区"),("limit","100")])["items"]
    stations=[s for s in stations if s["name"]=="平水开发区"]
    emit("STATIONS",[{k:s.get(k) for k in ("id","name")} for s in stations])
    for station in stations:
        sid=station["id"]
        data=get("stations/"+sid+"/routes",[("limit","100")])
        routes=data["items"]
        focus=[r for r in routes if r["name"] in ("60","60路","61","61路","61A","61A路")]
        emit("FOCUS_ROUTES",{"station":sid,"routes":[{k:r.get(k) for k in ("name","segment_id","position","start_name","end_name")} for r in focus]})
        # Reproduce the App's batches of five without exceeding the gateway limit.
        for n in range(0,len(focus),5):
            batch=focus[n:n+5]
            targets=[("target",f'{r["segment_id"]},{r["position"]},{sid}') for r in batch]
            try:
                combined=get("app/arrivals/batch",targets)["items"]
                original=get("arrivals/batch",targets)["items"]
            except (OSError,ValueError,KeyError) as e:
                emit("BATCH_ERROR",{"targets":targets,"error":str(e)})
                continue
            for item,old,route in zip(combined,original,batch):
                hist=item.get("historical_reference") or {}
                emit("RESULT",{"route":route["name"],"destination":route["end_name"],
                    "segment":item.get("segment_id"),"position":item.get("position"),"station":item.get("station_id"),
                    "status":item.get("status"),"old_status":old.get("status"),"mode":item.get("reference_mode"),
                    "live_count":len(item.get("arrivals") or []),"reference_count":len(hist.get("samples") or []),
                    "live_source_status":item.get("live_source_status"),"history_status":item.get("history_status"),
                    "upstream_reason":old.get("reason"),"upstream_error":old.get("error"),
                    "reference_first":[s["reference_at"] for s in hist.get("samples",[])[:2]]})
    print("STATION_PROBE_DONE",flush=True)
if __name__=="__main__":main()
