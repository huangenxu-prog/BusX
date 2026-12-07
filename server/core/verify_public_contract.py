"""Read-only release gate: exercise deployed API without requiring any bus data."""
import json
import math
import re
from urllib.parse import urlencode
from urllib.request import urlopen

BASE="https://8.153.96.190/busx/v1/app/arrivals/batch"
TARGET="202617300258,1,202655211122110506884000"

def verify_reference(row,full_day=False):
    assert row["status"] in ("candidate_only","no_reference")
    assert row["is_realtime"] is False and row["publication"]=="disabled"
    epochs=row["reference_epochs"];clocks=row["departure_clocks"]
    assert isinstance(epochs,list) and all(type(v) in (int,float) and math.isfinite(v) for v in epochs)
    assert isinstance(clocks,list) and all(isinstance(v,str) and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]",v) for v in clocks)
    assert isinstance(row["samples"],list)
    assert epochs==sorted(set(epochs)) and clocks==sorted(set(clocks))
    assert bool(epochs)==(row["status"]=="candidate_only")
    if full_day:assert bool(clocks)==bool(epochs)
    else:assert not clocks

def verify_origin(row):verify_reference(row,full_day=True)

def verify_arrival(row):
    mode=row["reference_mode"]
    assert mode in ("realtime","historical_candidate","pending","unavailable","error")
    assert row["history_status"] in ("ok","error")
    assert row["live_source_status"] in ("ok","error")
    if mode=="historical_candidate":
        h=row["historical_reference"];verify_reference(h)
        assert h["status"]=="candidate_only"
        assert (h["segment_id"],h["position"],h["station_id"])==(row["segment_id"],row["position"],row["station_id"])
        assert row["status"] in ("not_verified","unavailable","empty","no_prediction")
        assert not row["arrivals"]
    else:assert row["historical_reference"] is None
    if mode=="realtime":assert row["status"]=="predicted" and isinstance(row["arrivals"],list) and row["arrivals"]
    if mode=="pending":assert row["status"]=="refresh_pending"
    if mode=="unavailable":assert row["status"] in ("not_verified","unavailable","empty","no_prediction")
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
