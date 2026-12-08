"""Read-only per-operating-pattern dossier; preserve partially established facts."""
import argparse
import json
import datetime as dt
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro, ident, path_for


def unique(values):
    v = sorted(set(x for x in values if x))
    return v[0] if len(v) == 1 else None


def station_name(stations, code):
    return unique(stations.get(code, ()))


def interval(seq, origin, destination):
    a = [i for i, s in enumerate(seq) if s == origin]
    b = [i for i, s in enumerate(seq) if s == destination]
    if len(a) != 1 or len(b) != 1 or a[0] >= b[0]:
        return None
    return tuple(seq[a[0]:b[0]+1])


def build(c, plans, start, end):
    lines = defaultdict(set)
    segments = defaultdict(list)
    station_labels = defaultdict(set)
    station_coordinates = defaultdict(set)
    rel_labels = defaultdict(set)
    order = defaultdict(lambda: defaultdict(set))
    dual = defaultdict(lambda: defaultdict(set))
    owners = defaultdict(set)
    existing = defaultdict(list)
    for oid, name in c.execute("SELECT official_id,name FROM busx_lines"):
        if ident(oid) and name:
            lines[ident(oid)].add(str(name).strip())
    for sid, oid, lid, name, o, d in c.execute("""
        SELECT s.id,s.official_id,l.official_id,l.name,s.start_name,s.end_name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id
    """):
        segments[ident(oid)].append((sid,ident(lid),name,o,d))
    for oid, name, lat, lon in c.execute("SELECT official_id,name,latitude,longitude FROM busx_stations"):
        if ident(oid):
            if name: station_labels[ident(oid)].add(str(name).strip())
            if lat is not None and lon is not None:
                station_coordinates[ident(oid)].add((str(lat),str(lon)))
    for oid, raw in c.execute("SELECT segment_id,payload FROM official_relations"):
        r=json.loads(raw)
        lid, seg, st=map(ident,(r.get("line_id"),r.get("segmentid"),r.get("station_id")))
        if not lid or not seg or seg!=ident(oid) or not st:continue
        key=(lid,seg)
        owners[seg].add(lid)
        name=str(r.get("station_name") or "").strip()
        if name:rel_labels[st].add(name)
        for field,target in (("station_number",order),("station_dual_order",dual)):
            try:p=int(r.get(field))
            except (ValueError,TypeError):continue
            if 1<=p<999:target[key][p].add(st)
    for sid,p,st in c.execute("""
        SELECT r.segment_id,r.position,s.official_id FROM busx_route_stops r
        LEFT JOIN busx_stations s ON s.id=r.station_id ORDER BY r.segment_id,r.position
    """):
        existing[sid].append((p,ident(st)))
    retired=set()
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_retired_segments'").fetchone():
        retired={r[0] for r in c.execute("SELECT id FROM busx_retired_segments")}
    groups=defaultdict(lambda:defaultdict(list))
    for lid,seg,o,d,day,t in plans.execute("""
        SELECT line_id,segment_id,origin_code,destination_code,service_date,departure
        FROM plans WHERE service_date BETWEEN ? AND ? ORDER BY service_date,departure
    """,(start,end)):
        groups[tuple(map(ident,(lid,seg,o,d)))][day].append(t)
    modes=[]
    for (lid,seg,o,d),days in sorted(groups.items()):
        key=(lid,seg)
        exact=[r for r in segments[seg] if r[1]==lid]
        direct=exact[0] if len(exact)==1 else None
        label=(direct[2] if direct and direct[2] else unique(lines[lid]))
        endpoint_names=[station_name(station_labels,x) for x in (o,d)]
        reasons=[]
        if not label:reasons.append("line_name_missing_or_ambiguous")
        if not all(endpoint_names):reasons.append("endpoint_name_missing_or_ambiguous")
        if not direct:reasons.append("exact_catalogue_identity_missing_or_ambiguous")
        if direct and direct[0] in retired:reasons.append("catalogue_retired")
        if owners[seg] and owners[seg]!={lid}:reasons.append("relation_owner_conflict")
        evidence={}
        p,err=path_for(order[key],o,d)
        if p:evidence["official_single_order"]=tuple(s for _,s in p)
        q,derr=path_for(dual[key],o,d)
        if q:evidence["official_dual_order"]=tuple(s for _,s in q)
        if direct and direct[0] not in retired:
            raw=existing[direct[0]]
            if raw and [i for i,_ in raw]==list(range(1,len(raw)+1)) and all(s for _,s in raw):
                candidate=interval([s for _,s in raw],o,d)
                if candidate:
                    evidence["existing_catalogue"]=candidate
                    if all(s in order[key].get(i,set()) for i,s in raw):
                        evidence["existing_supported_at_each_official_position"]=candidate
        paths=set(evidence.values())
        selected=next(iter(paths)) if len(paths)==1 else None
        if not selected:reasons.append("path_missing" if not paths else "path_sources_disagree")
        names=[station_name(station_labels,s) for s in selected or ()]
        if selected and not all(names):reasons.append("path_station_names_incomplete")
        daily={}
        for day,times in sorted(days.items()):
            valid=[]
            for t in times:
                try:
                    value=dt.datetime.fromisoformat(t) if len(t)>8 else dt.datetime.combine(dt.date.fromisoformat(day),dt.time.fromisoformat(t))
                    if value.date().isoformat()!=day:raise ValueError()
                    valid.append(value.isoformat(sep=" ",timespec="seconds"))
                except (ValueError,TypeError):
                    reasons.append("invalid_departure")
            daily[day]={"records":len(times),"departures":valid,
                        "first":min(valid,default=None),"last":max(valid,default=None)}
        corroborated=bool(selected and (
            ("existing_supported_at_each_official_position" in evidence) or
            ("official_single_order" in evidence and "official_dual_order" in evidence)))
        status="review"
        if not reasons and corroborated:status="archive_dossier_consistent"
        elif label and all(endpoint_names) and selected and all(names):status="complete_candidate_needs_review"
        elif label and all(endpoint_names):status="identity_endpoints_schedule_filled"
        modes.append({"line_id":lid,"segment_id":seg,"line_name":label,
            "line_name_candidates":sorted(lines[lid]),"origin_code":o,"destination_code":d,
            "origin_name":endpoint_names[0],"destination_name":endpoint_names[1],
            "origin_relation_labels":sorted(rel_labels[o]),"destination_relation_labels":sorted(rel_labels[d]),
            "catalogue_segment_id":direct[0] if direct else None,
            "catalogue_segment_candidates":[{"id":r[0],"parent":r[1],"name":r[2]} for r in segments[seg]],
            "official_relation_owners":sorted(owners[seg]),
            "path_evidence":{k:list(v) for k,v in evidence.items()},
            "single_order_issue":err,"dual_order_issue":derr,
            "stops":[{"position":i,"station_id":s,"name":n,
                      "relation_names":sorted(rel_labels[s]),
                      "coordinates":sorted(station_coordinates[s])}
                     for i,(s,n) in enumerate(zip(selected or (),names),1)],
            "daily":daily,"status":status,"review_reasons":sorted(set(reasons))})
    summary={"modes":len(modes),"line_ids":len({m["line_id"] for m in modes}),
        "line_name_filled":sum(bool(m["line_name"]) for m in modes),
        "both_endpoints_filled":sum(bool(m["origin_name"] and m["destination_name"]) for m in modes),
        "path_filled":sum(bool(m["stops"]) for m in modes),
        "path_all_names_filled":sum(bool(m["stops"] and all(s["name"] for s in m["stops"])) for m in modes),
        "schedule_records":sum(d["records"] for m in modes for d in m["daily"].values()),
        "status":dict(Counter(m["status"] for m in modes)),
        "review_reasons":dict(Counter(r for m in modes for r in m["review_reasons"])),
        "missing_exact_catalogue_breakdown":dict(Counter(
          "same_segment_other_parent" if m["catalogue_segment_candidates"] else "segment_absent"
          for m in modes if m["catalogue_segment_id"] is None))}
    return {"publication":"disabled","date_window":[start,end],
            "qualification":"archived planned operation; candidate topology; no present-operation certification",
            "summary":summary,"modes":modes}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--legacy",type=Path,required=True)
    p.add_argument("--plans",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--start",default="2026-11-29")
    p.add_argument("--end",default="2026-12-05")
    a=p.parse_args()
    if not 0 <= (dt.date.fromisoformat(a.end)-dt.date.fromisoformat(a.start)).days <=31:
        p.error("invalid date range")
    if a.output.exists() or a.output.resolve() in (a.legacy.resolve(),a.plans.resolve()):
        p.error("new output required")
    assert interval(["a","b","c"],"b","c")==("b","c")
    assert interval(["a","b","a"],"a","b") is None
    with closing(ro(a.legacy)) as c, closing(ro(a.plans)) as plans:
        c.execute("BEGIN");plans.execute("BEGIN")
        result=build(c,plans,a.start,a.end)
    if not result["modes"]:raise ValueError("no plans")
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result["summary"],ensure_ascii=False,indent=2))
    for m in result["modes"]:
        if m["line_id"]=="26" and m["segment_id"]=="116445":
            print(json.dumps({k:m[k] for k in ("line_name","origin_name","destination_name","status","review_reasons")},ensure_ascii=False))
    print("ROUTE_DOSSIER_V2_OK",a.output)


if __name__=="__main__":
    main()
