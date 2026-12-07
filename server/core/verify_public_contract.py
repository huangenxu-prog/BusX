"""Read-only release gate: exercise deployed API without requiring any bus data."""
import json
from urllib.parse import urlencode
from urllib.request import urlopen

BASE="https://8.153.96.190/busx/v1/app/arrivals/batch"
TARGET="202617300258,1,202655211122110506884000"

def verify_origin(row):
    assert row["status"] in ("candidate_only","no_reference")
    assert row["is_realtime"] is False
    assert isinstance(row["reference_epochs"],list)
    assert isinstance(row["departure_clocks"],list)
    assert isinstance(row["samples"],list)

def verify_arrival(row):
    mode=row["reference_mode"]
    assert mode in ("realtime","historical_candidate","pending","unavailable","error")
    assert row["history_status"] in ("ok","error")
    assert row["live_source_status"] in ("ok","error")
    if mode=="historical_candidate":verify_origin(row["historical_reference"])
    else:assert row["historical_reference"] is None
    if mode=="realtime":assert row["status"]=="predicted" and row["arrivals"]
    if mode=="error":assert row["status"] in ("source_error","target_changed")

def query(params):
    with urlopen(BASE+"?"+urlencode(params),timeout=25) as response:
        rows=json.load(response)["items"]
    assert len(rows)==1
    row=rows[0]
    assert (row["segment_id"],row["position"],row["station_id"])==("202617300258",1,"202655211122110506884000")
    return row

if __name__=="__main__":
    verify_origin(query({"scope":"origin_day","target":TARGET}))
    verify_arrival(query({"target":TARGET}))
    print("PUBLIC_APP_CONTRACT_OK")
