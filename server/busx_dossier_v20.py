"""V20: restore only 623 route dossiers 848 and 849 from V19 observed evidence.

Station-order evidence and station metadata confidence are distinct. Missing or
conflicting metadata is explicitly pending, never guessed; no production writes.
"""
import argparse
import json
import math
import sqlite3
from collections import defaultdict, Counter
from contextlib import closing
from pathlib import Path
from busx_dossier_v19 import ident
from busx_route_dossier import ro
from busx_detail import norm

TARGETS={848:("17300416",41,"2"),849:("17300419",42,"1")}
PARENT="500623"

def coord(lat,lon):
    try:
        a,b=float(lat),float(lon)
        if 29<=a<=31 and 119<=b<=122:return a,b
    except (ValueError,TypeError):pass

def distance(a,b):
    # Local equirectangular distance; used only for small disagreement review.
    return 6371000*math.hypot(math.radians(a[0]-b[0]),math.radians(a[1]-b[1])*math.cos(math.radians((a[0]+b[0])/2)))

def label(local,master,other):
    # Prefer a unique exact-ID master label when also present in relation
    # evidence; preserve conflicting names as variants, not silent corrections.
    all_names=local|master|other
    if len({norm(n) for n in all_names})==1 and all_names:
        return sorted(master or local or other)[0],"exact_physical_id_consistent"
    if len({norm(n) for n in master})==1 and master and ({norm(n) for n in master}&{norm(n) for n in local}):
        return sorted(master)[0],"master_label_with_variants_review"
    return None,"name_missing_or_conflicting"

def location(local,master,other):
    all_coords=local|master|other
    if len(all_coords)==1:
        return list(all_coords),"exact_physical_id_single_coordinate"
    if len(master)==1:
        m=next(iter(master))
        if all(distance(m,p)<=30 for p in all_coords):
            return [m],"master_coordinate_within_30m_review"
    return [],"coordinate_missing_or_conflicting"

def collect(legacy,wanted):
    names=defaultdict(set); xy=defaultdict(set)
    # Only look up the 83 observed station occurrences' physical IDs.
    # No matching by name or by neighboring coordinates.
    for oid,payload in legacy.execute("SELECT segment_id,payload FROM official_relations"):
        r=json.loads(payload,parse_float=str)
        lid,seg,s=map(ident,(r.get("line_id"),r.get("segmentid"),r.get("station_id")))
        if s not in wanted or not lid or not seg or seg!=ident(oid):continue
        key=(lid,seg,s)
        n=str(r.get("station_name") or "").strip()
        if n:names[key].add(n)
        p=coord(r.get("lat"),r.get("lon"))
        if p:xy[key].add(p)
    master_names=defaultdict(set);master_xy=defaultdict(set)
    for sid,n,lat,lon in legacy.execute("SELECT official_id,name,latitude,longitude FROM busx_stations"):
        s=ident(sid)
        if s not in wanted:continue
        if n and str(n).strip():master_names[s].add(str(n).strip())
        p=coord(lat,lon)
        if p:master_xy[s].add(p)
    # Exact same physical ID in other relation rows is supporting evidence,
    # not a second independent source or a different station.
    other_names=defaultdict(set);other_xy=defaultdict(set)
    for key,ns in names.items():other_names[key[2]].update(ns)
    for key,cs in xy.items():other_xy[key[2]].update(cs)
    return names,xy,master_names,master_xy,other_names,other_xy

def compare_prior(prior, observed):
    # A shorter same-endpoint path that is an ordered subsequence is
    # compatible with an insertion of stops, not proof of a new revision.
    # Extra historical stations, reversed order or different endpoints
    # remain a conflict; do not fill the canonical stops table.
    if not prior:
        return "no_prior_path"
    if prior == {observed}:
        return "exact_prior_match"
    for old in prior:
        if len(old)<2 or old[0]!=observed[0] or old[-1]!=observed[-1]:
            return "prior_path_conflict"
        it=iter(observed)
        if not all(any(p==q for q in it) for p in old):
            return "prior_path_conflict"
    return "observed_extension_review"

def test():
    a=(30.0,120.0);b=(30.0001,120.0);c=(30.01,120.0)
    assert label({"甲"},{"甲"},set())[0]=="甲"
    assert label({"甲","甲站"},{"甲"},set())[1]=="master_label_with_variants_review"
    assert label({"甲"},{"乙"},set())[0] is None
    assert location({a,b},{a},set())[0]==[a]
    assert location({a,c},{a},set())[0]==[]
    assert location(set(),set(),{b})[0]==[b]
    assert location(set(),set(),set())[0]==[]
    seq=("a","b","x","c")
    assert compare_prior(set(),seq)=="no_prior_path"
    assert compare_prior({seq},seq)=="exact_prior_match"
    assert compare_prior({("a","b","c"),seq},seq)=="observed_extension_review"
    assert compare_prior({("a","x","b","c")},seq)=="prior_path_conflict"
    assert compare_prior({("a","b","y","c")},seq)=="prior_path_conflict"
    assert compare_prior({("b","c")},seq)=="prior_path_conflict"
    print("V20_TEST_OK",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=Path("/opt/busx-official-plans/route_dossiers_v19.sqlite3"))
    p.add_argument("--output",type=Path,default=Path("/opt/busx-official-plans/route_dossiers_v20.sqlite3"))
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--report",type=Path,default=Path("/opt/busx-tianditu/v19-recovery.json"))
    p.add_argument("--results",type=Path,default=Path("/opt/busx-tianditu/v20-recovery.json"))
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args();test()
    if a.self_test:return
    if a.output.exists() or a.results.exists() or len({x.resolve() for x in (a.input,a.output,a.legacy,a.report,a.results)})!=5:
        p.error("new distinct outputs required")
    report=json.loads(a.report.read_text())
    if report.get("publication")!="disabled" or report.get("targets")!=25:
        raise ValueError("unexpected V19 report")
    chosen={}
    for r in report["results"]:
        did=r["id"]
        if did not in TARGETS:continue
        seg,count,direction=TARGETS[did]
        if did in chosen or r["line_id"]!=PARENT or r["segment_id"]!=seg or r["result"]!="station_name_or_coordinate_unresolved":
            raise ValueError("unexpected 623 dossier report")
        e=r["evidence"];cs=e["candidates"]
        if len(cs)!=1:raise ValueError("ambiguous observed path")
        c=cs[0];seq=tuple(c["physical_ids"]);dual=tuple(c["event_ids"])
        if len(seq)!=count or len(set(seq))!=count or len(dual)!=count or len(set(dual))!=count or c["directions"]!=[direction] or len(set(c["dates"]))<2 or c["other_segments_with_same_event_path"] or c["observed_sequences"]<2:
            raise ValueError("invalid observed evidence")
        if dual[0] not in e["origin_event_ids"] or dual[-1] not in e["destination_event_ids"]:
            raise ValueError("event endpoints disagree")
        chosen[did]=(seq,dual,c)
    if set(chosen)!=set(TARGETS):raise ValueError("both target reports required")
    created=False
    try:
        with closing(ro(a.input)) as src,closing(ro(a.legacy)) as legacy:
            src.execute("BEGIN");legacy.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):
                raise ValueError("unpublished input required")
            rows=src.execute("SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status,evidence FROM dossiers WHERE id IN (848,849) ORDER BY id").fetchall()
            if len(rows)!=2:raise ValueError("target missing")
            names,coords,mn,mc,on,oc=collect(legacy,{s for seq,_,_ in chosen.values() for s in seq})
            with a.output.open("xb"):pass
            created=True
            with closing(sqlite3.connect(a.output,uri=True)) as db:
                src.backup(db);db.execute("PRAGMA foreign_keys=ON")
                db.execute("ATTACH DATABASE ? AS original",(a.input.resolve().as_uri()+"?mode=ro",))
                results=[];counts=Counter()
                with db:
                    for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
                        seq,dual,c=chosen[did]
                        if (lid,seg)!=(PARENT,TARGETS[did][0]) or (seq[0],seq[-1])!=(o,d):
                            raise ValueError("V19 dossier identity mismatch")
                        if db.execute("SELECT 1 FROM stops WHERE dossier_id=?",(did,)).fetchone():
                            raise ValueError("existing path not overwritten")
                        issues={x[0] for x in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
                        if "catalogue_retired" in issues:raise ValueError("retired dossier")
                        info=json.loads(raw)
                        prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
                        prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
                        comparison=compare_prior(prior,seq)
                        comparison_report={"classification":comparison,
                            "observed_path":list(seq),
                            "prior_paths":[{"stations":list(p),
                                "missing_from_observed":[x for x in p if x not in seq],
                                "new_in_observed":[x for x in seq if x not in p]}
                                for p in sorted(prior)]}
                        if comparison=="prior_path_conflict":
                            # Preserve the entire dossier unchanged. A data
                            # conflict is a per-target outcome, not a batch error.
                            counts[comparison]+=1
                            results.append({"id":did,"segment_id":seg,"result":comparison,
                                "prior_comparison":comparison_report})
                            print("V20",did,comparison,json.dumps(comparison_report,ensure_ascii=False),flush=True)
                            continue
                        stops=[];reviews=[];flags=set()
                        if comparison=="observed_extension_review":
                            flags.add("v20_prior_path_extension_review")
                        print("V20_PRIOR",did,json.dumps(comparison_report,ensure_ascii=False),flush=True)
                        for i,(s,q) in enumerate(zip(seq,dual),1):
                            key=(lid,seg,s)
                            n,nreason=label(names[key],mn[s],on[s])
                            xy,xreason=location(coords[key],mc[s],oc[s])
                            endpoint=origin if i==1 else destination if i==len(seq) else None
                            if endpoint:
                                variants=names[key]|mn[s]|on[s]
                                if norm(endpoint) not in {norm(x) for x in variants}:
                                    n=None;nreason="endpoint_label_unconfirmed"
                                elif n and norm(n)!=norm(endpoint):
                                    flags.add("v20_endpoint_alias_review")
                            if n is None:flags.add("station_name_missing")
                            if not xy:flags.add("station_coordinate_review")
                            if nreason.endswith("_review"):flags.add("v20_station_name_variant_review")
                            if xreason.endswith("_review"):flags.add("v20_coordinate_variation_review")
                            if nreason!="exact_physical_id_consistent" or xreason!="exact_physical_id_single_coordinate":
                                reviews.append({"position":i,"station_id":s,"event_id":q,"name":n,
                                    "name_result":nreason,"coordinate_result":xreason,
                                    "selected_coordinates":xy,"relation_names":sorted(names[key]),
                                    "master_names":sorted(mn[s]),"same_id_names":sorted(on[s]),
                                    "relation_coords":sorted(coords[key]),"master_coords":sorted(mc[s]),
                                    "same_id_coords":sorted(oc[s])})
                            # Preserve actual ordered identity even when a coordinate
                            # is absent. NULL name / [] coordinates are explicit gaps.
                            stops.append((did,i,s,n,json.dumps(xy,ensure_ascii=False)))
                        issues.difference_update(("path_missing","path_conflict","station_name_missing","station_coordinate_review"))
                        issues.update(flags);issues.add("v20_observed_path_candidate_review")
                        complete=bool(name and origin and destination and all(s[3] and len(json.loads(s[4]))==1 for s in stops) and "invalid_or_missing_departures" not in issues)
                        status="filled_needs_review" if complete else "incomplete"
                        result="restored_candidate" if complete else "path_restored_metadata_review"
                        db.executemany("INSERT INTO stops(dossier_id,position,station_id,name,coordinates) VALUES(?,?,?,?,?)",stops)
                        info.update(status=status,issues=sorted(issues),v20_evidence={"v19_path":c,"prior_comparison":comparison_report,"station_metadata_reviews":reviews})
                        db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
                        db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
                        db.executemany("INSERT INTO pending(dossier_id,reason) VALUES(?,?)",((did,r) for r in sorted(issues)))
                        counts[result]+=1;counts["stops_added"]+=len(stops)
                        counts["missing_names"]+=sum(s[3] is None for s in stops)
                        counts["missing_or_conflicting_coordinates"]+=sum(not json.loads(s[4]) for s in stops)
                        item={"id":did,"segment_id":seg,"stations":len(stops),"result":result,
                              "missing_names":sum(s[3] is None for s in stops),
                              "missing_or_conflicting_coordinates":sum(not json.loads(s[4]) for s in stops),
                              "metadata_reviews":reviews,"prior_comparison":comparison_report}
                        results.append(item)
                        print("V20",did,result,"stops",len(stops),"metadata_reviews",len(reviews),flush=True)
                        for r in reviews:print(json.dumps(r,ensure_ascii=False),flush=True)
                    db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','20')")
                    for table in ("dossiers","stops","pending","plans"):
                        key="id" if table=="dossiers" else "dossier_id"
                        where="" if table=="plans" else " WHERE "+key+" NOT IN (848,849)"
                        for left,right in (("main","original"),("original","main")):
                            sql=f"SELECT 1 FROM (SELECT * FROM {left}.{table}{where} EXCEPT SELECT * FROM {right}.{table}{where}) LIMIT 1"
                            if db.execute(sql).fetchone():raise ValueError("non-target or plan change")
                    if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
                summary={"targets":2,"counts":dict(counts),"publication":"disabled","results":results}
        with a.results.open("x",encoding="utf8") as f:json.dump(summary,f,ensure_ascii=False,indent=2)
        print(json.dumps({k:v for k,v in summary.items() if k!="results"},ensure_ascii=False))
        print("ROUTE_DOSSIER_V20_OK",a.output,a.results)
    except BaseException:
        if created:a.output.unlink(missing_ok=True)
        raise

if __name__=="__main__":main()
