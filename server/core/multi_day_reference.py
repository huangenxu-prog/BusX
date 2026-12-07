"""Select one actual historical day per target, never merge different trips.
Use the same weekday/weekend class first; fall back to other days when needed.
A partial day is evidence, not a complete timetable.
"""
import datetime as dt
from business_query import metadata
from yesterday_reference import reference

def select_day(c,did,position,now,full_day=False):
    target=now.date()
    meta=metadata(c)
    candidates=[]
    for offset in range(1,8):
        day=target-dt.timedelta(days=offset)
        iso=day.isoformat()
        if not meta['start']<=iso<meta['end_exclusive']:continue
        row=reference(c,did,position,target.isoformat(),source_date=iso)
        samples=[s for s in row['samples'] if full_day or
                 dt.datetime.fromisoformat(s['reference_at']).replace(tzinfo=now.tzinfo)>=now]
        if not samples:continue
        same=(day.weekday()<5)==(target.weekday()<5)
        hours=len({s['reference_at'][11:13] for s in samples})
        # For origin schedules prefer wider observed time coverage within a day class.
        # For arrival estimates prefer the most recent matching day.
        rank=(same,hours if full_day else 0,-offset)
        candidates.append((rank,dict(row,samples=samples,
            reference_method='representative_observed_day',
            day_type_match=same,observed_hour_count=hours)))
    if not candidates:return None
    return max(candidates,key=lambda x:x[0])[1]
