"""Offline dossier enrichment from original official line and relation rows.

Never writes an input database or promotes candidates. Numbering offsets are
candidate evidence, not proof of a dated route revision. Preserve v2 evidence.
"""
import argparse
import json
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ident, ro, path_for


def number(x):
    try:
        n = int(x)
        return n if 1 <= n < 999 else None
    except (TypeError, ValueError):
        return None


def collect(c):
    routes = defaultdict(set)
    segowners = defaultdict(set)
    relations = defaultdict(set)
    labels = defaultdict(set)
    for oid, raw in c.execute("SELECT segment_id,payload FROM official_lines"):
        r = json.loads(raw)
        lid, seg = ident(r.get("line_id")), ident(r.get("id"))
        if not lid or not seg or seg != ident(oid):
            continue
        name = str(r.get("line_name") or "").strip()
        routes[lid,seg].add((name,str(r.get("line_up") or ""),str(r.get("line_down") or "")))
        segowners[seg].add(lid)
    for oid, raw in c.execute("SELECT segment_id,payload FROM official_relations"):
        r = json.loads(raw)
        lid, seg, st = map(ident,(r.get("line_id"),r.get("segmentid"),r.get("station_id")))
        if not lid or not seg or not st or seg != ident(oid):
            continue
        p,q = number(r.get("station_number")),number(r.get("station_dual_order"))
        relations[lid,seg].add((p,q,st))
        name = str(r.get("station_name") or "").strip()
        if name:
            labels[st].add(name)
    return routes,segowners,relations,labels


def candidates(rows, origin, destination):
    by_kind = defaultdict(lambda: defaultdict(set))
    for p,q,s in rows:
        if p is not None:by_kind["single"][p].add(s)
        if q is not None:by_kind["dual"][q].add(s)
        if p is not None and q is not None:
            by_kind["constant_offset_%d"%(q-p)][p].add(s)
    out = {}
    for label,positions in sorted(by_kind.items()):
        path,_ = path_for(positions,origin,destination)
        if path:
            out[label] = tuple(s for _,s in path)
    return out


def enrich(data, evidence):
    routes,owners,relations,labels = evidence
    result = []
    for old in data["modes"]:
        m = dict(old)
        lid,seg,o,d = map(ident,(m["line_id"],m["segment_id"],m["origin_code"],m["destination_code"]))
        key = lid,seg
        raw = sorted(routes.get(key,()))
        raw_names = sorted({r[0] for r in raw if r[0]})
        raw_relation = relations.get(key,set())
        raw_paths = candidates(raw_relation,o,d)
        allpaths = set(raw_paths.values())
        oldpath = tuple(s["station_id"] for s in m["stops"])
        if oldpath:allpaths.add(oldpath)
        selected = next(iter(allpaths)) if len(allpaths)==1 else None
        names = {s["station_id"]:s["name"] for s in m["stops"] if s["name"]}
        def label(st):
            # Reuse existing identified names; new labels remain explicit raw candidates.
            if st in names:return names[st]
            options = labels.get(st,set())
            return next(iter(options)) if len(options)==1 else None
        e = {"raw_line_rows":[{"name":n,"line_up":u,"line_down":d} for n,u,d in raw],
             "raw_line_owners":sorted(owners.get(seg,set())),
             "exact_raw_line":bool(raw),
             "exact_raw_relation":bool(raw_relation),
             "raw_name_candidates":raw_names,
             "raw_path_candidates":{k:list(v) for k,v in raw_paths.items()},
             "path_status":"one_candidate" if selected else "conflicting_candidates" if allpaths else "missing",
             "candidate_stops":[{"position":i,"station_id":s,"name":label(s),
                                   "relation_names":sorted(labels.get(s,set()))}
                                  for i,s in enumerate(selected or (),1)]}
        e["candidate_line_name"]=raw_names[0] if len(raw_names)==1 else None
        e["line_name_disagrees_with_catalogue"]=bool(e["candidate_line_name"] and m["line_name"] and e["candidate_line_name"]!=m["line_name"])
        e["ownership_status"]=(
            "raw_line_and_relation_agree" if raw and raw_relation and owners.get(seg)=={lid}
            else "raw_line_owner_ambiguous" if len(owners.get(seg,set()))>1
            else "raw_line_only" if raw else "raw_relation_only" if raw_relation
            else "other_raw_owner" if owners.get(seg) else "no_raw_evidence")
        e["new_path_candidate"]=bool(not oldpath and selected)
        m["official_enrichment"]=e
        result.append(m)
    missing=[m for m in result if not m["catalogue_segment_id"]]
    wrong=[m for m in missing if m["catalogue_segment_candidates"]]
    def group(rows):
        return dict(Counter(m["official_enrichment"]["ownership_status"] for m in rows))
    summary={
      "modes":len(result),
      "raw_official_ownership_all":group(result),
      "missing_catalogue_ownership":group(missing),
      "same_segment_other_parent_ownership":group(wrong),
      "raw_name_candidates_for_missing_names":sum(not m["line_name"] and bool(m["official_enrichment"]["candidate_line_name"]) for m in result),
      "raw_name_disagreements":sum(m["official_enrichment"]["line_name_disagrees_with_catalogue"] for m in result),
      "new_path_candidates":sum(m["official_enrichment"]["new_path_candidate"] for m in result),
      "new_paths_all_names_present":sum(m["official_enrichment"]["new_path_candidate"] and all(s["name"] for s in m["official_enrichment"]["candidate_stops"]) for m in result),
      "path_evidence_status":dict(Counter(m["official_enrichment"]["path_status"] for m in result)),
      "retained_plan_records":sum(d["records"] for m in result for d in m["daily"].values())}
    return {**data,"modes":result,"enrichment_summary":summary}


def self_test():
    rows={(1,1,"a"),(2,2,"b"),(3,3,"c"),(2,12,"x"),(3,13,"y")}
    assert candidates(rows,"a","c")["constant_offset_0"]==("a","b","c")
    assert "single" not in candidates(rows,"a","c")
    assert not candidates({(1,1,"a"),(3,3,"c")},"a","c")
    assert not candidates({(1,1,"a"),(2,2,"a"),(3,3,"c")},"a","c")
    assert not candidates({(1,1,"a"),(2,2,"b")},"b","a")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists() or a.output.resolve() in (a.legacy.resolve(),a.input.resolve()):
        p.error("new output required")
    self_test()
    data=json.loads(a.input.read_text())
    if data.get("publication")!="disabled":raise ValueError("expected unpublished dossier")
    with closing(ro(a.legacy)) as c:
        c.execute("BEGIN")
        result=enrich(data,collect(c))
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result["enrichment_summary"],ensure_ascii=False,indent=2))
    for m in result["modes"]:
        if (m["line_id"],m["segment_id"])==("26","116445"):
            e=m["official_enrichment"]
            print(json.dumps({"name":m["line_name"],"origin":m["origin_name"],"destination":m["destination_name"],
                "ownership":e["ownership_status"],"paths":{k:len(v) for k,v in e["raw_path_candidates"].items()},
                "path_status":e["path_status"]},ensure_ascii=False))
    print("ROUTE_DOSSIER_V3_OK",a.output)


if __name__=="__main__":
    main()
