"""Read-only seven completed Shanghai days operating roster audit; no publication."""
import argparse
import datetime as dt
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Shanghai")


def ro(path):
    c = sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro", uri=True, timeout=10)
    c.execute("PRAGMA query_only=ON")
    c.execute("BEGIN")
    return c


def has(c, table):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def scan(c, start, end):
    required = {"id","line_id","station","event_time","vehicle","direction","event_type"}
    if not required <= {r[1] for r in c.execute("PRAGMA table_info(events)")}:
        raise ValueError("unexpected event schema")
    days = {}
    seen = defaultdict(set)
    stations = defaultdict(set)
    # Even malformed/conflicting rows protect a line from a zero-event claim.
    for day, count, lines, first, last, hours in c.execute("""
        SELECT substr(event_time,1,10),count(*),count(DISTINCT line_id),
        min(event_time),max(event_time),count(DISTINCT substr(event_time,12,2))
        FROM events WHERE event_time>=? AND event_time<? GROUP BY 1
    """, (start,end)):
        days[day] = dict(records=count,lines=lines,first=first,last=last,observed_hours=hours)
    for lid, day in c.execute("""SELECT DISTINCT line_id,substr(event_time,1,10)
        FROM events WHERE event_time>=? AND event_time<?""",(start,end)):
        if lid: seen[str(lid)].add(day)
    # A conflicting event is not operational proof, but its line is not zero evidence.
    conflict = "AND NOT EXISTS (SELECT 1 FROM event_conflicts q WHERE q.id=e.id)" if has(c,"event_conflicts") else ""
    for lid, station, day in c.execute("""SELECT DISTINCT line_id,station,substr(event_time,1,10)
        FROM events e WHERE event_time>=? AND event_time<? AND event_type IN ('1','2')
        AND trim(coalesce(vehicle,'')) NOT IN ('','0','999')
        AND trim(coalesce(station,'')) NOT IN ('','0','999') """+conflict,(start,end)):
        if lid: stations[str(lid),str(station)].add(day)
    if has(c,"event_conflicts"):
        for raw, in c.execute("SELECT payload FROM event_conflicts WHERE event_time>=? AND event_time<?",(start,end)):
            try:
                row=json.loads(raw)
                if row[1]: seen[str(row[1])].add(row[3][:10])
            except (ValueError,TypeError,IndexError): raise ValueError("malformed conflict payload")
    state={}
    if has(c,"collector_state"):
        for key, raw in c.execute("SELECT key,value FROM collector_state WHERE key IN ('active','last_sweep')"):
            value=json.loads(raw)
            state[key]={k:value.get(k) for k in ("cutoff","page","coverage","head_time","last_oldest","completed_at","boundary_anomalies","reason")}
    return days,seen,stations,state


def classify(rows, seen, valid, official_stops):
    # Only exact official parent/segment identities. Shared stops are ambiguous.
    owners=defaultdict(set)
    for (line,seg), stops in official_stops.items():
        for station in stops: owners[line,station].add(seg)
    result=[]
    for sid,seg,lid,line,name,origin,destination in rows:
        line=str(line or "")
        seg=str(seg or "")
        known=bool(line and line not in ("0","999") and seg and seg not in ("0","999"))
        events=seen.get(line,set())
        exclusive=set()
        possible=set()
        seq=official_stops.get((line,seg),set())
        for station in seq:
            observed=valid.get((line,station),set())
            possible.update(observed)
            if owners[line,station]=={seg}:exclusive.update(observed)
        if not known:status="identity_unknown"
        elif not events:status="zero_parent_events_review"
        elif exclusive:status="direction_evidence"
        elif possible:status="shared_stop_evidence_keep"
        else:status="parent_active_direction_unresolved_keep"
        result.append(dict(segment_id=sid,official_segment_id=seg,local_line_id=lid,official_line_id=line,
            name=name,origin=origin,destination=destination,status=status,
            parent_event_days=sorted(events),exclusive_station_days=sorted(exclusive),possible_station_days=sorted(possible)))
    return result


def run(legacy,stage,sources,end):
    start=end-dt.timedelta(days=7)
    dates=[(start+dt.timedelta(days=i)).isoformat() for i in range(7)]
    sources_info=[]
    seen=defaultdict(set)
    valid=defaultdict(set)
    with closing(ro(legacy)) as c:
        retired={r[0] for r in c.execute("SELECT id FROM busx_retired_segments")} if has(c,"busx_retired_segments") else set()
        rows=[r for r in c.execute("""SELECT s.id,s.official_id,l.id,l.official_id,l.name,s.start_name,s.end_name
              FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id ORDER BY l.name,s.id""") if r[0] not in retired]
    if not rows:raise ValueError("empty catalogue")
    official_stops=defaultdict(set)
    with closing(ro(stage)) as c:
        digest=c.execute("SELECT digest FROM active_snapshots WHERE kind='relations'").fetchone()
        if not digest:raise ValueError("missing official relations")
        for line,seg,station in c.execute("""SELECT DISTINCT official_id,segment_id,event_station_id
            FROM station_observations WHERE digest=?""",digest):
            if all(str(v or "") not in ("","0","999") for v in (line,seg,station)):
                official_stops[str(line),str(seg)].add(str(station))
    for path in sources:
        if not Path(path).is_file():
            sources_info.append(dict(path=str(path),status="missing"));continue
        with closing(ro(path)) as c:
            days,raw,operating,state=scan(c,start.isoformat(),end.isoformat())
        for k,v in raw.items():seen[k].update(v)
        for k,v in operating.items():valid[k].update(v)
        sources_info.append(dict(path=str(path),status="read",days=days,collector_state=state))
    if not any(s["status"]=="read" for s in sources_info):raise ValueError("no readable event sources")
    coverage=[]
    for day in dates:
        # Do not sum overlapping source counts or claim completeness from volume.
        ds=[s["days"][day] for s in sources_info if s["status"]=="read" and day in s["days"]]
        coverage.append(dict(date=day,max_source_records=max((d["records"] for d in ds),default=0),
            max_source_lines=max((d["lines"] for d in ds),default=0),
            max_source_hours=max((d["observed_hours"] for d in ds),default=0),
            first=min((d["first"] for d in ds),default=None),last=max((d["last"] for d in ds),default=None)))
    report=classify(rows,seen,valid,official_stops)
    zero=[r for r in report if r["status"]=="zero_parent_events_review"]
    return dict(start=start.isoformat(),end_exclusive=end.isoformat(),days=coverage,sources=sources_info,
        coverage="unverified",publication="disabled",retired_excluded=len(retired),
        counts=dict(Counter(r["status"] for r in report)),directions=len(report),
        zero_parent_lines=len({r["official_line_id"] for r in zero}),zero_parent_directions=len(zero),
        missing_days=[d["date"] for d in coverage if not d["max_source_records"]],
        candidates=zero,all_directions=report)


def self_test():
    rows=[("s1","a","l1","L","1","A","B"),("s2","b","l1","L","1","B","A"),
          ("s3","c","l2","M","2","C","D"),("s4","d","l3","N","3","E","F")]
    out=classify(rows,{"L":{"2026-12-01"},"N":{"2026-12-01"}},
        {("L","x"):{"2026-12-01"}},{("L","a"):{"x","y"},("L","b"):{"y"}})
    assert [r["status"] for r in out]==["direction_evidence","parent_active_direction_unresolved_keep",
        "zero_parent_events_review","parent_active_direction_unresolved_keep"]
    assert classify(rows,{"L":{"2026-12-01"}},{("L","y"):{"2026-12-01"}},
        {("L","a"):{"y"},("L","b"):{"y"}})[0]["status"]=="shared_stop_evidence_keep"
    print("ROSTER_SELF_TEST_OK")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--legacy",type=Path)
    p.add_argument("--stage",type=Path)
    p.add_argument("--events",type=Path,action="append",default=[])
    p.add_argument("--end",type=dt.date.fromisoformat,default=dt.datetime.now(ZONE).date())
    p.add_argument("--output",type=Path)
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:return self_test()
    if not (a.legacy and a.stage and a.events and a.output):p.error("legacy, stage, events and new output required")
    if a.output.suffix!=".json" or a.output.exists():p.error("new JSON report required")
    if a.end>dt.datetime.now(ZONE).date():p.error("only completed days")
    report=run(a.legacy,a.stage,list(dict.fromkeys(p.resolve() for p in a.events)),a.end)
    with a.output.open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k not in ("all_directions","candidates")},ensure_ascii=False,indent=2))
    print("ZERO_PARENT_LINE_CANDIDATES", " / ".join(sorted({r["name"] for r in report["candidates"]})))
    print("REPORT",a.output)


if __name__=="__main__":main()
