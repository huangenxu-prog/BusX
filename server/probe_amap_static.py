"""Optional static bus lookup. Never supplies real-time arrivals.
Docs: https://lbs.amap.com/api/webservice/guide/api-advanced/bus-inquiry
"""
import argparse
import json
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import URLError

def parse(payload):
    if not isinstance(payload, dict) or str(payload.get("status")) != "1":
        raise ValueError("Bus lookup unsuccessful; check API entitlement and quota.")
    lines = payload.get("buslines")
    if not isinstance(lines, list):
        raise ValueError("Invalid buslines response.")
    return [
        {
            "id": line.get("id"),
            "name": line.get("name"),
            "origin": line.get("start_stop"),
            "destination": line.get("end_stop"),
            "first": line.get("start_time"),
            "last": line.get("end_time"),
            "stops": [
                {"id": stop.get("id"), "name": stop.get("name"), "location": stop.get("location")}
                for stop in (line.get("busstops") or [])
                if isinstance(stop, dict)
            ],
            "coordinate_system": "GCJ-02",
            "source": "amap_static",
            "realtime_available": False,
        }
        for line in lines if isinstance(line, dict)
    ]

def lookup(keyword, key):
    params = urlencode({"key": key, "keywords": keyword, "city": "330600",
                        "extensions": "all", "offset": 20, "page": 1, "output": "JSON"})
    request = Request("https://restapi.amap.com/v3/bus/linename?" + params,
                      headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Oversized response.")
        return parse(json.loads(raw))
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("Lookup failed. Check credentials, access, and network.") from None

def self_test():
    sample = {"status": "1", "buslines": [
        {"id": "sample", "name": "测试线路", "end_stop": "测试终点",
         "start_time": "0600", "end_time": "2200",
         "busstops": [{"id": "s1", "name": "测试站", "location": "120.0,30.0"}]}
    ]}
    result = parse(sample)
    assert len(result) == 1 and result[0]["stops"][0]["id"] == "s1"
    assert result[0]["first"] == "0600" and result[0]["realtime_available"] is False
    assert parse({"status": "1", "buslines": []}) == []
    try:
        parse({"status": "0"})
    except ValueError:
        pass
    else:
        raise AssertionError("Failed response accepted")
    print("Offline parser self-test passed (synthetic data only).")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("keyword", nargs="?")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    else:
        key = os.environ.get("AMAP_WEB_KEY")
        if not key or not args.keyword:
            parser.error("Set AMAP_WEB_KEY and provide a route keyword.")
        print(json.dumps(lookup(args.keyword, key), ensure_ascii=False, indent=2))
