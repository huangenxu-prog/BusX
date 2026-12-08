"""Build one official-evidence dossier per scheduled operating pattern.

Read only from the two input databases. Never publish or change a mapping.
Plan dates are historical; absence of a plan is not proof of retirement.
A path between endpoints is a candidate, not proof of the current full route.
"""
import argparse
import datetime as dt
import json
import sqlite3
import tempfile
import os
from collections import Counter, defaultdict
from pathlib import Path
from contextlib import closing


def ident(v):
    v = str(v).strip() if v is not None else ""
    return v if v not in ("", "0", "999") else ""


def ro(path):
    return sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro", uri=True)


def path_for(positions, origin, destination):
    """Never infer missing stops, reverse a path, or pick among alternatives."""
    if not origin or not destination:
        return None, "missing_endpoint"
    starts = [p for p, ss in positions.items() if origin in ss]
    ends = [p for p, ss in positions.items() if destination in ss]
    if len(starts) != 1 or len(ends) != 1:
        return None, "endpoint_missing_or_ambiguous"
    a, b = starts[0], ends[0]
    if a >= b:
        return None, "endpoint_order_or_loop_review"
    if any(len(positions.get(p, set())) != 1 for p in range(a, b+1)):
        return None, "path_gap_or_multiple_stations"
    return [(p, next(iter(positions[p]))) for p in range(a, b+1)], None


def build(c, plans, start, end):
    names = defaultdict(set)
    segments = defaultdict(list)
    stations = defaultdict(list)
    positions = defaultdict(lambda: defaultdict(set))
    observations = defaultdict(lambda: defaultdict(set))
    for sid, oid, lid, label, origin, destination in c.execute("""
        SELECT s.id,s.official_id,l.official_id,l.name,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id
    """):
        key = ident(lid), ident(oid)
        segments[key].append((sid, label, origin, destination))
        if label:
            names[key[0]].add(label)
    for sid, label in c.execute("SELECT official_id,name FROM busx_stations"):
        if ident(sid) and label:
            stations[ident(sid)].append(label)
    for oid, raw in c.execute("SELECT segment_id,payload FROM official_relations"):
        r = json.loads(raw)
        lid, seg, st = map(ident, (r.get("line_id"), r.get("segmentid"), r.get("station_id")))
        if not lid or not seg or seg != ident(oid) or not st:
            continue
        try:
            p = int(r.get("station_number"))
        except (ValueError, TypeError):
            continue
        if not 1 <= p < 999:
            continue
        key = lid, seg
        positions[key][p].add(st)
        observations[key][(p, st)].add((str(r.get("station_name") or "").strip(),
            str(r.get("station_dual_order") or ""), str(r.get("lon") or ""),
            str(r.get("lat") or "")))
    existing = defaultdict(list)
    for sid, p, st in c.execute("""
        SELECT r.segment_id,r.position,s.official_id
        FROM busx_route_stops r JOIN busx_stations s ON s.id=r.station_id
        ORDER BY r.segment_id,r.position
    """):
        existing[sid].append((p, ident(st)))
    retired = set()
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_retired_segments'").fetchone():
        retired = {r[0] for r in c.execute("SELECT id FROM busx_retired_segments")}
    schedules = defaultdict(lambda: defaultdict(list))
    for lid, seg, o, d, day, departure in plans.execute("""
        SELECT line_id,segment_id,origin_code,destination_code,service_date,departure
        FROM plans WHERE service_date BETWEEN ? AND ?
        ORDER BY service_date,departure
    """, (start, end)):
        schedules[tuple(map(ident,(lid,seg,o,d)))][day].append(departure)
    modes = []
    for (lid, seg, o, d), days in sorted(schedules.items()):
        key = lid, seg
        catalogue = segments[key]
        path, problem = path_for(positions[key], o, d)
        flags = []
        if not lid or not seg:
            flags.append("missing_route_identity")
        if len(catalogue) != 1:
            flags.append("catalogue_segment_missing_or_ambiguous")
        sid, label, _, _ = catalogue[0] if len(catalogue)==1 else (None,None,None,None)
        if sid in retired:
            flags.append("catalogue_retired")
        if not label:
            flags.append("line_name_unverified")
        if problem:
            flags.append(problem)
        stops = []
        for p, st in path or []:
            variants = sorted(observations[key][(p, st)])
            official_names = sorted({v[0] for v in variants if v[0]})
            catalogue_names = sorted(set(stations[st]))
            label_ok = (len(official_names)==1 and len(catalogue_names)==1
                        and official_names==catalogue_names and len(stations[st])==1)
            if not label_ok:
                flags.append("station_name_or_identity_review")
            stops.append({"position":p,"station_id":st,
                "name":official_names[0] if label_ok else None,
                "relation_names":official_names,"catalogue_names":catalogue_names,
                "relation_variants":[{"name":a,"dual_order":b,"lon":x,"lat":y} for a,b,x,y in variants]})
        # Exact official positions are required for a positive catalogue comparison.
        matches = bool(path and sid and existing[sid] and
                       all((p,st) in existing[sid] for p,st in path))
        if path and sid and existing[sid] and not matches:
            flags.append("existing_sequence_differs")
        if any(not all(isinstance(x,str) and x.strip() for x in ts) for ts in days.values()):
            flags.append("invalid_departure_value")
        if not flags:
            status = "existing_path_rechecked" if matches else "official_path_candidate"
        else:
            status = "review"
        full = bool(path and set(positions[key])==set(range(1,len(path)+1))
                    and path[0][0]==1 and path[-1][0]==len(path))
        modes.append({"line_id":lid,"segment_id":seg,"catalogue_segment_id":sid,
            "line_name":label,"parent_name_candidates":sorted(names[lid]),
            "origin_code":o,"destination_code":d,
            "origin_name":stops[0]["name"] if stops else None,
            "destination_name":stops[-1]["name"] if stops else None,
            "path_scope":"full_relation" if full else "endpoint_interval" if path else None,
            "stops":stops,"daily":{day:{"plan_records":len(ts),"departures":ts}
                                  for day,ts in sorted(days.items())},
            "status":status,"review_reasons":sorted(set(flags))})
    seen = {(m["line_id"],m["segment_id"]) for m in modes}
    unplanned = [{"line_id":k[0],"segment_id":k[1],"catalogue_segments":v,
                 "status":"no_plan_in_selected_archive_window"}
                 for k,v in sorted(segments.items()) if k not in seen]
    summary = {"modes":len(modes),"line_ids":len({m["line_id"] for m in modes}),
        "line_segment_pairs":len(seen),"status":dict(Counter(m["status"] for m in modes)),
        "review_reasons":dict(Counter(r for m in modes for r in m["review_reasons"])),
        "catalogue_pairs_without_archive_plan":len(unplanned),
        "plan_records":sum(x["plan_records"] for m in modes for x in m["daily"].values())}
    return {"publication":"disabled","date_window":[start,end],
        "qualification":"historical plans and official relation candidates; not proof of present operation",
        "summary":summary,"modes":modes,"catalogue_without_plan":unplanned}


def self_test():
    assert path_for({1:{"a"},2:{"b"},3:{"c"}},"b","c")==([(2,"b"),(3,"c")],None)
    assert path_for({1:{"a"},3:{"c"}},"a","c")[0] is None
    assert path_for({1:{"a"},2:{"b","x"},3:{"c"}},"a","c")[0] is None
    assert path_for({1:{"a"},2:{"a"},3:{"c"}},"a","c")[0] is None
    assert path_for({1:{"a"},2:{"b"}},"b","a")[0] is None


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--legacy",type=Path,required=True)
    p.add_argument("--plans",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--start",default="2026-11-29")
    p.add_argument("--end",default="2026-12-05")
    a=p.parse_args()
    if not 0 <= (dt.date.fromisoformat(a.end)-dt.date.fromisoformat(a.start)).days <= 31:
        p.error("invalid date range")
    if a.output.exists() or a.output.resolve() in (a.legacy.resolve(),a.plans.resolve()):
        p.error("new output file required")
    self_test()
    with closing(ro(a.legacy)) as c, closing(ro(a.plans)) as plans:
        c.execute("BEGIN");plans.execute("BEGIN")
        result=build(c,plans,a.start,a.end)
    if not result["summary"]["modes"]:
        raise ValueError("no archived plans in selected window")
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result["summary"],ensure_ascii=False,indent=2))
    for m in result["modes"]:
        if m["line_id"]=="26" and m["segment_id"]=="116445":
            print(json.dumps({k:m[k] for k in ("line_name","origin_name","destination_name","path_scope","status","review_reasons")},ensure_ascii=False))
    print("ROUTE_DOSSIER_AUDIT_OK",a.output)


if __name__=="__main__":
    main()
