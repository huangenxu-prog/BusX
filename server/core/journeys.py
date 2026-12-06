"""Conservative offline journey candidates from ordered observed events.

Only complete observed sequences qualify. Incomplete, contradictory and
ambiguous sequences are discarded. Masked vehicle IDs are not proof of
vehicle identity: output remains candidate evidence, never publication.
"""
import datetime as dt
from collections import defaultdict

def observed_candidates(events,station_ids):
    if len(station_ids)<2 or len(set(station_ids))!=len(station_ids):
        raise ValueError("repeated-stop or incomplete path needs separate evidence")
    groups=defaultdict(list)
    for e in events:
        vehicle,direction,station,kind,stamp=e
        if not vehicle or direction not in ("1","2") or kind not in ("1","2"):continue
        try:t=dt.datetime.fromisoformat(stamp)
        except (ValueError,TypeError):continue
        if t.tzinfo is not None:continue
        groups[(vehicle,direction,t.date())].append((t,station,kind))
    out=[]
    for (vehicle,direction,day),rows in groups.items():
        start=None
        pos=0
        last=None
        evidence=[]
        for t,s,k in sorted(set(rows)):
            if s==station_ids[0] and k=="2":
                start=t;pos=1;last=t;evidence=[(t.isoformat(),s,k)];continue
            if start is None:continue
            if t<=last or t-start>dt.timedelta(hours=4):
                start=None;continue
            if s==station_ids[pos-1]:
                continue
            if s!=station_ids[pos]:
                start=None;continue
            if k!="1":continue
            evidence.append((t.isoformat(),s,k));last=t;pos+=1
            if pos==len(station_ids):
                out.append({"date":day.isoformat(),"departure":start.strftime("%H:%M"),
                    "vehicle":vehicle,"direction":direction,"evidence":evidence,
                    "status":"candidate"})
                start=None
    return sorted(out,key=lambda r:(r["date"],r["departure"],r["vehicle"]))
