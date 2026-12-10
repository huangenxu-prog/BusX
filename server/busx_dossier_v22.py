"""V22: only 210 route dossiers 782/783; exact prior path corroborated by repeated observations. Preserve differing historical paths as review evidence; never publish."""
import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro
from busx_detail import norm
from busx_dossier_v20 import collect, label, location, compare_prior

TARGETS={782,783}
EXPECTED={782:("500210","17300427",32,"2"),783:("500210","17300428",30,"1")}

def revision_match(prior,seq):
    if seq not in prior:
        return "prior_exact_match_required"
    if any(len(p)<2 or p[0]!=seq[0] or p[-1]!=seq[-1] for p in prior):
        return "prior_endpoint_conflict"
    return "exact_prior_match_with_alternative_review" if len(prior)>1 else "exact_prior_match"

def ordered_subset(a,b):
    if len(a)<2 or len(a)>len(b) or a[0]!=b[0] or a[-1]!=b[-1]:
        return False
    it=iter(b)
    return all(any(x==y for y in it) for x in a)

def choose(cs):
    if any(not c["physical_ids"] for c in cs):
        return None,"unmapped_event_path"
    for c in cs:
        s=c["physical_ids"];q=c["event_ids"]
        if len(s)<2 or len(s)!=len(q) or len(set(s))!=len(s) or len(set(q))!=len(q):
            return None,"invalid_or_repeated_stop_path"
    repeated=[c for c in cs if len(set(c["dates"]))>=2 or c["observed_sequences"]>1]
    if len(repeated)!=1:
        return None,"multiple_recurring_paths"
    main=repeated[0]
    if len(set(main["dates"]))<3 or main["observed_sequences"]<5:
        return None,"insufficient_repeated_evidence"
    if len(main["directions"])!=1 or main["directions"][0] not in ("1","2"):
        return None,"direction_ambiguous"
    if main["other_segments_with_same_event_path"]:
        return None,"shared_segment_path"
    for c in cs:
        if c is main:continue
        if c["directions"]!=main["directions"] or len(set(c["dates"]))!=1 or c["observed_sequences"]!=1:
            return None,"competing_path_review"
        # Require exact ordered (event ID, physical ID) pairs, not just lengths.
        a=list(zip(c["event_ids"],c["physical_ids"]))
        b=list(zip(main["event_ids"],main["physical_ids"]))
        if len(a)>=len(b) or not ordered_subset(a,b):
            return None,"non_subsequence_alternative"
    return main,"unique_repeated_path_with_singleton_subsequences"

def test():
    def c(ids,days,samples,physical=True,shared=()):
        return {"event_ids":list(ids),"physical_ids":list(ids) if physical else [],
                "dates":list(range(days)),"observed_sequences":samples,
                "directions":["2"],"other_segments_with_same_event_path":list(shared)}
    m=c("abcd",5,20);s=c("acd",1,1)
    assert choose([m,s])[0] is m
    assert choose([m,c("ad",1,1)])[0] is m
    assert choose([m,c("acbd",1,1)])[0] is None
    assert choose([m,c("acd",2,2)])[0] is None
    assert choose([m,c("acd",1,1,False)])[0] is None
    assert choose([c("abcd",5,20,shared=("x",)),s])[0] is None
    assert choose([c("abcd",2,10),s])[0] is None
    assert not ordered_subset("bc","abcd")
    seq=("a","b","c","d")
    assert revision_match({seq,("a","x","c","d")},seq)=="exact_prior_match_with_alternative_review"
    assert revision_match({("a","x","c","d")},seq)=="prior_exact_match_required"
    assert revision_match({seq,("x","c","d")},seq)=="prior_endpoint_conflict"
    assert revision_match({seq},seq)=="exact_prior_match"
    print("V22_TEST_OK",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    base=Path("/opt/busx-official-plans");reports=Path("/opt/busx-tianditu")
    p.add_argument("--input",type=Path,default=base/"route_dossiers_v21.sqlite3")
    p.add_argument("--output",type=Path,default=base/"route_dossiers_v22.sqlite3")
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--report",type=Path,default=reports/"v19-recovery.json")
    p.add_argument("--results",type=Path,default=reports/"v22-recovery.json")
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args();test()
    if a.self_test:return
    if a.output.exists() or a.results.exists() or len({x.resolve() for x in (a.input,a.output,a.legacy,a.report,a.results)})!=5:
        p.error("distinct new outputs required")
    report=json.loads(a.report.read_text())
    if report.get("publication")!="disabled" or report.get("targets")!=25:
        raise ValueError("unexpected report")
    selected=[r for r in report["results"] if r["id"] in TARGETS and r["result"]=="multiple_observed_physical_paths"]
    if len(selected)!=2 or {r["id"] for r in selected}!=TARGETS:
        raise ValueError("unexpected target list")
    byid={r["id"]:r for r in selected}
    chosen={did:choose(r["evidence"]["candidates"]) for did,r in byid.items()}
    for did,(c,reason) in chosen.items():
        lid,seg,n,direction=EXPECTED[did]
        rr=byid[did]
        if (rr["line_id"],rr["segment_id"])!=(lid,seg):
            raise ValueError("unexpected target identity")
        if c and (len(c["physical_ids"])!=n or c["directions"]!=[direction] or len(set(c["dates"]))<5):
            chosen[did]=(None,"unexpected_observed_path")
    created=False
    try:
        with closing(ro(a.input)) as src,closing(ro(a.legacy)) as legacy:
            src.execute("BEGIN");legacy.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):
                raise ValueError("unpublished input required")
            marks=",".join("?" for _ in TARGETS);params=sorted(TARGETS)
            rows=src.execute("SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status,evidence FROM dossiers WHERE id IN ("+marks+") ORDER BY id",params).fetchall()
            if len(rows)!=2:raise ValueError("target missing")
            wanted={s for c,_ in chosen.values() if c for s in c["physical_ids"]}
            names,coords,mn,mc,on,oc=collect(legacy,wanted)
            with a.output.open("xb"):pass
            created=True
            with closing(sqlite3.connect(a.output,uri=True)) as db:
                src.backup(db);db.execute("PRAGMA foreign_keys=ON")
                db.execute("ATTACH DATABASE ? AS original",(a.input.resolve().as_uri()+"?mode=ro",))
                results=[];counts=Counter()
                with db:
                    for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
                        r=byid[did];c,reason=chosen[did]
                        if (lid,seg)!=(r["line_id"],r["segment_id"]):raise ValueError("report identity mismatch")
                        result={"id":did,"name":name,"segment_id":seg,"selection":reason,
                                "candidates":r["evidence"]["candidates"]}
                        issues={x[0] for x in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
                        if db.execute("SELECT 1 FROM stops WHERE dossier_id=?",(did,)).fetchone():
                            c=None;reason="existing_path_preserved"
                        elif "catalogue_retired" in issues:
                            c=None;reason="retired_review"
                        if c:
                            seq=tuple(c["physical_ids"]);dual=tuple(c["event_ids"])
                            e=r["evidence"]
                            if (seq[0],seq[-1])!=(o,d) or dual[0] not in e["origin_event_ids"] or dual[-1] not in e["destination_event_ids"]:
                                raise ValueError("endpoint mismatch")
                            info=json.loads(raw)
                            prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
                            prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
                            comparison=revision_match(prior,seq)
                            result["prior_comparison"]=comparison
                            result["prior_paths"]=[list(x) for x in sorted(prior)]
                            if comparison in ("prior_exact_match_required","prior_endpoint_conflict"):
                                c=None;reason=comparison
                        if c:
                            stops=[];reviews=[];flags={"v22_observed_path_candidate_review"}
                            if comparison=="exact_prior_match_with_alternative_review":flags.add("v22_alternative_historical_path_review")
                            for i,(s,q) in enumerate(zip(seq,dual),1):
                                key=lid,seg,s
                                n,nreason=label(names[key],mn[s],on[s])
                                xy,xreason=location(coords[key],mc[s],oc[s])
                                endpoint=origin if i==1 else destination if i==len(seq) else None
                                if endpoint:
                                    if norm(endpoint) not in {norm(x) for x in names[key]|mn[s]|on[s]}:
                                        n=None;nreason="endpoint_label_unconfirmed"
                                    elif n and norm(n)!=norm(endpoint):flags.add("v22_endpoint_alias_review")
                                if n is None:flags.add("station_name_missing")
                                if not xy:flags.add("station_coordinate_review")
                                if nreason.endswith("_review"):flags.add("v22_station_name_variant_review")
                                if xreason.endswith("_review"):flags.add("v22_coordinate_variation_review")
                                if nreason!="exact_physical_id_consistent" or xreason!="exact_physical_id_single_coordinate":
                                    reviews.append({"position":i,"station_id":s,"event_id":q,"name":n,"name_result":nreason,
                                        "coordinate_result":xreason,"selected_coordinates":xy,
                                        "relation_names":sorted(names[key]),"master_names":sorted(mn[s]),"same_id_names":sorted(on[s]),
                                        "relation_coords":sorted(coords[key]),"master_coords":sorted(mc[s]),"same_id_coords":sorted(oc[s])})
                                stops.append((did,i,s,n,json.dumps(xy,ensure_ascii=False)))
                            issues.difference_update(("path_missing","path_conflict","station_name_missing","station_coordinate_review"))
                            issues.update(flags)
                            complete=bool(name and origin and destination and all(s[3] and len(json.loads(s[4]))==1 for s in stops) and "invalid_or_missing_departures" not in issues)
                            status="filled_needs_review" if complete else "incomplete"
                            reason="restored_candidate" if complete else "path_restored_metadata_review"
                            db.executemany("INSERT INTO stops(dossier_id,position,station_id,name,coordinates) VALUES(?,?,?,?,?)",stops)
                            info.update(status=status,issues=sorted(issues),v22_evidence={"selected":c,
                                "all_observed_paths":result["candidates"],"prior_comparison":comparison,"prior_paths":result["prior_paths"],"metadata_reviews":reviews})
                            db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
                            db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
                            db.executemany("INSERT INTO pending(dossier_id,reason) VALUES(?,?)",((did,x) for x in sorted(issues)))
                            counts["stops_added"]+=len(stops)
                            counts["missing_names"]+=sum(s[3] is None for s in stops)
                            counts["missing_or_conflicting_coordinates"]+=sum(not json.loads(s[4]) for s in stops)
                            result.update(stations=len(stops),selected_path=c,metadata_reviews=reviews)
                        result["result"]=reason;results.append(result);counts[reason]+=1
                        print("V22",did,name,reason,"stations",result.get("stations",0),flush=True)
                    db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','22')")
                    for table in ("dossiers","stops","pending","plans"):
                        key="id" if table=="dossiers" else "dossier_id"
                        where="" if table=="plans" else " WHERE "+key+" NOT IN ("+marks+")"
                        args=[] if table=="plans" else params+params
                        for left,right in (("main","original"),("original","main")):
                            sql=f"SELECT 1 FROM (SELECT * FROM {left}.{table}{where} EXCEPT SELECT * FROM {right}.{table}{where}) LIMIT 1"
                            if db.execute(sql,args).fetchone():raise ValueError("unexpected non-target change")
                    if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                        raise ValueError("integrity")
                summary={"targets":2,"counts":dict(counts),"publication":"disabled","results":results}
        with a.results.open("x",encoding="utf8") as f:json.dump(summary,f,ensure_ascii=False,indent=2)
        print(json.dumps({k:v for k,v in summary.items() if k!="results"},ensure_ascii=False))
        print("ROUTE_DOSSIER_V22_OK",a.output,a.results)
    except BaseException:
        if created:a.output.unlink(missing_ok=True)
        raise

if __name__=="__main__":main()
