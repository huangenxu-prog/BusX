"""Read-only historical planned origin times; never observed or live ETA.

Legacy clients call yesterday's sample an actual observation. Until the client
understands source_semantics, only prior days 2..7 are eligible. The index is
immutable for the process; refresh via an explicitly validated deployment.
"""
import datetime as dt
import json
import re
from pathlib import Path
from app_reference import ZONE

ID=re.compile(r"2026[A-Za-z0-9_-]+")
CLOCK=re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]")
SEMANTICS="historical_planned_departure_not_observed"

class PlannedOrigins:
    @classmethod
    def load(cls,path):
        path=Path(path).resolve(strict=True)
        if path.stat().st_size>32*1024**2:raise ValueError("plan index too large")
        def unique(pairs):
            result={}
            for k,v in pairs:
                if k in result:raise ValueError("duplicate JSON key")
                result[k]=v
            return result
        return cls(json.loads(path.read_text(),object_pairs_hook=unique))

    def __init__(self,data):
        if (data.get("schema")!=1 or data.get("publication")!="disabled"
                or data.get("source_semantics")!=SEMANTICS):
            raise ValueError("invalid plan index")
        start=dt.date.fromisoformat(data["window_start"])
        end=dt.date.fromisoformat(data["window_end"])
        if not 0<=(end-start).days<=6:raise ValueError("invalid index window")
        rows=data["schedules"]
        if not isinstance(rows,dict) or len(rows)!=data["directions"] or len(rows)>10000:
            raise ValueError("invalid index cardinality")
        self.rows={}
        for sid,row in rows.items():
            oid=row["official_segment_id"]
            seq=row["stations"]
            if (not ID.fullmatch(sid) or sid!="2026"+oid or not 2<=len(seq)<=998
                    or any(not ID.fullmatch(s) for s in seq)
                    or seq[0]!=row["origin_station_id"] or seq[-1]!=row["destination_station_id"]):
                raise ValueError("invalid index identity")
            dates={}
            for day,clocks in row["dates"].items():
                d=dt.date.fromisoformat(day)
                if not start<=d<=end or not isinstance(clocks,list) or not clocks or len(clocks)>2000:
                    raise ValueError("invalid schedule date")
                if any(not isinstance(v,str) or not CLOCK.fullmatch(v) for v in clocks) or clocks!=sorted(set(clocks)):
                    raise ValueError("invalid schedule clock")
                dates[d]=tuple(clocks)
            if not dates:raise ValueError("empty schedule")
            self.rows[sid]=(oid,tuple(seq),dates)

    def references(self,legacy,keys,now):
        if now.tzinfo is None:raise ValueError("timezone required")
        now=now.astimezone(ZONE)
        target=now.date()
        retired=bool(legacy.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='busx_retired_segments'").fetchone())
        result={}
        for key in keys:
            sid,pos,station=key
            row=self.rows.get(sid)
            if pos!=1 or not row:continue
            oid,seq,dates=row
            if station!=seq[0]:continue
            if retired and legacy.execute("SELECT 1 FROM busx_retired_segments WHERE id=?",(sid,)).fetchone():continue
            identity=legacy.execute("SELECT id FROM busx_segments WHERE official_id=?",(oid,)).fetchall()
            if identity!=[(sid,)]:continue
            actual=legacy.execute("""SELECT r.position,r.station_id,s.official_id
                FROM busx_route_stops r JOIN busx_stations s ON s.id=r.station_id
                WHERE r.segment_id=? ORDER BY r.position""",(sid,)).fetchall()
            if actual!=[(i,s,s[4:]) for i,s in enumerate(seq,1)]:continue
            # Same service day class first; never combine multiple days.
            candidates=[d for d in dates if 2<=(target-d).days<=7]
            if not candidates:continue
            source=max(candidates,key=lambda d:((d.weekday()<5)==(target.weekday()<5),d))
            times=[dt.time.fromisoformat(v) for v in dates[source]]
            stamps=[dt.datetime.combine(target,t,tzinfo=ZONE) for t in times]
            samples=[{"planned_at":dt.datetime.combine(source,t).isoformat(),
                      "reference_at":dt.datetime.combine(target,t).isoformat()} for t in times]
            result[key]={
                "segment_id":sid,"position":pos,"station_id":station,
                "date":target.isoformat(),"source_date":source.isoformat(),
                "status":"candidate_only","is_realtime":False,"publication":"disabled",
                "coverage":"unverified","event_semantics":SEMANTICS,
                "source_semantics":SEMANTICS,"reference_method":"historical_official_plan",
                "day_type_match":(source.weekday()<5)==(target.weekday()<5),
                "samples":samples,"reference_epochs":sorted({t.timestamp() for t in stamps}),
                "departure_clocks":sorted({t.strftime("%H:%M") for t in stamps})
            }
        return result
