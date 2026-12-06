"""Quantify previous-day reference availability for exact catalogue mappings."""
import argparse
import datetime as dt
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from zoneinfo import ZoneInfo
from app_mapping import review
from yesterday_reference import reference

def audit(candidate,legacy,day):
    mappings=review(candidate,legacy)
    matched=[r for r in mappings["directions"] if r["status"]=="unique_candidate"]
    count=available=origins=arrivals=samples=directions=0
    example=None
    for r in matched:
        did=r["direction_id"]
        m=r["matches"][0]
        has=False
        for s in m["positions"]:
            pos=s["position"];count+=1
            result=reference(candidate,did,pos,day)
            if not result["samples"]:continue
            has=True;available+=1;samples+=len(result["samples"])
            if pos==1:origins+=1
            else:
                arrivals+=1
                if example is None:
                    example={"direction_id":did,"segment_id":m["segment_id"],
                             "station_id":s["station_id"],"position":pos,
                             "reference":result["samples"][:3]}
        directions+=int(has)
    return {"status":"reference_review_only","publication":"disabled",
            "date":day,"source_date":(dt.date.fromisoformat(day)-dt.timedelta(days=1)).isoformat(),
            "mapped_directions":len(matched),"directions_with_samples":directions,
            "mapped_stop_occurrences":count,"stops_with_samples":available,
            "origin_stops_with_samples":origins,"non_origin_stops_with_samples":arrivals,
            "sample_count":samples,"coverage":"unverified","example":example}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidate",type=Path,required=True)
    p.add_argument("--legacy",type=Path,required=True)
    p.add_argument("--date",type=dt.date.fromisoformat)
    a=p.parse_args()
    day=a.date or dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    with closing(sqlite3.connect(a.candidate.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as c,closing(sqlite3.connect(a.legacy.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as l:
        c.execute("BEGIN");l.execute("BEGIN")
        result=audit(c,l,day.isoformat())
    print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":main()
