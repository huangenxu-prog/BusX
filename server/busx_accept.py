"""HTTP acceptance on loopback. --live explicitly requests one verified target."""
import argparse
import json
import time
import urllib.request
from urllib.parse import urlencode

SEG = "202617301149"
STOP = "20261607121472"


def accept(get, live=False):
    health = get("/v1/health")
    if health["status"] != "ok" or not health["arrival_enabled"] or not health["live_enabled"]:
        raise ValueError("API readiness")
    static = get("/v1/segments/"+SEG)
    stops = static["stations"]
    if len(stops) != 19 or stops[10]["name"] != "平水开发区" or stops[10]["station_id"] != STOP:
        raise ValueError("D1001 stop identity")
    report = {"health": health, "static_station_count": len(stops)}
    if live:
        result = get("/v1/arrivals/batch?"+urlencode({"target": SEG+",11"}))["items"]
        if len(result)!=1 or (result[0]["segment_id"],result[0]["position"])!=(SEG,11):
            raise ValueError("batch target identity")
        report["arrival"] = result[0]
        report["vehicle"] = get("/v1/segments/"+SEG+"/live")
        report["observed_prediction"] = bool(result[0].get("arrivals"))
        report["observed_vehicle"] = bool(report["vehicle"].get("vehicles"))
        if get("/v1/segments/"+SEG)["stations"] != stops:
            raise ValueError("static fallback")
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true")
    a=p.parse_args()

    def get(path):
        with urllib.request.urlopen("http://127.0.0.1:8788"+path, timeout=15) as r:
            return json.load(r)
    for attempt in range(10):
        try:
            get("/v1/health")
            break
        except OSError:
            if attempt==9:
                raise
            time.sleep(0.5)
    report=accept(get,a.live)
    print(json.dumps(report,ensure_ascii=False))
    if a.live and (not report["observed_prediction"] or not report["observed_vehicle"]):
        raise SystemExit(3)


if __name__ == "__main__":
    main()
