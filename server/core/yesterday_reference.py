"""Yesterday's observed clock times as a candidate reference, never an ETA.

Event semantics are not independently verified. Position one uses source
event type 2; later stops use type 1, consistent with the candidate builder.
No interpolation, older-date fallback, live-provider calls or publication.
"""
import datetime as dt
from business_query import metadata,observations

def reference(c,did,position,day,source_date=None):
    target=dt.date.fromisoformat(day)
    source=source_date or (target-dt.timedelta(days=1)).isoformat()
    observed_day=dt.date.fromisoformat(source)
    if not 1 <= (target-observed_day).days <= 7:
        raise ValueError('reference date outside prior seven days')
    meta=metadata(c)
    if type(position) is not int or position<1:raise ValueError("invalid stop position")
    result={"status":"no_reference","date":target.isoformat(),"source_date":source,
            "timezone":"Asia/Shanghai","kind":"historical_clock_reference",
            "coverage":"unverified","event_semantics":"unverified","publication":"disabled",
            "is_realtime":False,"samples":[]}
    if not c.execute("SELECT 1 FROM stops WHERE direction_id=? AND position=?",(did,position)).fetchone():
        return dict(result,status="unknown_stop")
    if not meta["start"]<=source<meta["end_exclusive"]:
        return dict(result,reason="yesterday_outside_snapshot")
    samples=observations(c,did,position,source)["samples"]
    expected="2" if position==1 else "1"
    for sample in samples:
        stamp=dt.datetime.fromisoformat(sample["observed_at"])
        if stamp.tzinfo is not None or stamp.date().isoformat()!=source or sample["event_type"]!=expected:
            raise ValueError("unexpected source observation")
        result["samples"].append({"observed_at":sample["observed_at"],
            "reference_at":dt.datetime.combine(target,stamp.time()).isoformat(),
            "event_type":expected})
    if result["samples"]:
        result["status"]="candidate_only"
    else:result["reason"]="no_yesterday_observations"
    return result
