"""V23 final bounded pass over the 17 unresolved V19 dossiers. No production changes."""
import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ro
from busx_detail import norm
from busx_dossier_v20 import collect, label, location, compare_prior

TARGETS={780,808,810,824,825,836,837,852,855,857,863,881,988,1154,1191,1192,1202}
from collections import defaultdict
from busx_dossier_v19 import candidates, relation_data, event_rows, ident

def ordered_subset(a,b):
    if len(a)<2 or len(a)>len(b) or a[0]!=b[0] or a[-1]!=b[-1]:
        return False
    it=iter(b)
    return all(any(x==y for y in it) for x in a)

def physical_options(dual,pair,parent,prior,o,d):
    # Exact segment membership is preferred. A missing relation may use
    # a unique parent mapping ONLY if the entire physical path matches a
    # previously archived candidate. No arithmetic ID transformations.
    opts=[]; fallback=[]
    for q in dual:
        local=pair.get(q,set())
        broad=parent.get(q,set())
        if local:
            opts.append(local)
        elif len(broad)==1:
            opts.append(broad);fallback.append(q)
        else:
            opts.append(set())
    if not opts or o not in opts[0] or d not in opts[-1]:
        return [],fallback
    found=set()
    if not fallback and all(len(x)==1 for x in opts):
        found.add(tuple(next(iter(x)) for x in opts))
    for p in prior:
        if len(p)==len(dual) and p[0]==o and p[-1]==d and all(x in ss for x,ss in zip(p,opts)):
            found.add(p)
    return sorted(p for p in found if len(set(p))==len(p)),fallback

def assess(row,records,by_pair,by_line,prior,previous):
    did,lid,seg,o,d,*_=row
    pair=by_pair[lid,seg];parent=by_line[lid]
    siblings={s:mp for (l,s),mp in by_pair.items() if l==lid and s!=seg}
    # A physical endpoint must occur in an exact segment relation; its
    # event code can be ambiguous until an entire prior path corroborates it.
    starts={q for q,ss in pair.items() if o in ss}
    ends={q for q,ss in pair.items() if d in ss}
    detail={"origin_event_ids":sorted(starts),"destination_event_ids":sorted(ends),
            "observed_event_rows":len(records),"candidates":[],
            "previous_v19_candidates":previous.get("candidates",[]),
            "prior_paths":[list(p) for p in sorted(prior)]}
    if not starts or not ends or starts & ends:
        return None,"endpoint_relation_missing_or_overlapping",detail
    seen={ident(r[2]) for r in records}
    if not starts & seen or not ends & seen:
        return None,"endpoint_not_observed",detail
    matches=candidates(records,starts,ends)
    for dual,ev in sorted(matches.items()):
        paths,fallback=physical_options(dual,pair,parent,prior,o,d)
        # If an alternative segment contains every event code, identity
        # cannot be attributed exclusively to this segment, even when
        # the two segments map some codes to different physical stops.
        shared=[s for s,mp in siblings.items() if all(mp.get(q) for q in dual)]
        item={"event_ids":list(dual),"physical_options":[list(p) for p in paths],
              "physical_ids":list(paths[0]) if len(paths)==1 else [],
              "fallback_parent_event_ids":fallback,"shared_segments":sorted(shared),
              "ambiguous_exact_segment_ids":[q for q in dual if len(pair.get(q,set()))!=1],
              "parent_conflicting_ids":[q for q in dual if pair.get(q,set())!=parent.get(q,set())],
              "dates":sorted({x[0] for x in ev}),
              "directions":sorted({x[1] for x in ev}),
              "observed_sequences":len(set(ev))}
        detail["candidates"].append(item)
    cs=detail["candidates"]
    # Require recurring, complete, single-direction evidence. Every other
    # observed sequence must be compatible as an ordered subset of the
    # selected complete path. Recurring subsets need an exact archived
    # full-path match and must not be another exact archived operating path.
    strong=[]
    for c in cs:
        seq=tuple(c["physical_ids"])
        if not seq or len(c["dates"])<3 or c["observed_sequences"]<5 or len(c["directions"])!=1 or c["shared_segments"]:
            continue
        if (c["fallback_parent_event_ids"] or c["ambiguous_exact_segment_ids"] or c["parent_conflicting_ids"]) and seq not in prior:
            continue
        if prior and seq not in prior:
            continue
        strong.append(c)
    eligible=[]
    for main in strong:
        full=tuple(main["physical_ids"]);dual=tuple(main["event_ids"])
        if any(p[0]!=o or p[-1]!=d for p in prior if p):
            continue
        ok=True;recurring=[]
        for c in cs:
            if c is main:continue
            alt=tuple(c["event_ids"])
            if c["directions"]!=main["directions"] or not ordered_subset(alt,dual) or len(alt)>=len(dual):
                ok=False;break
            mapping=dict(zip(dual,full))
            expected=tuple(mapping[q] for q in alt)
            # A subset must be physically compatible. Unknown codes or
            # other possible physical paths are not silently discarded.
            if c["physical_options"]!=[list(expected)]:
                ok=False;break
            if len(c["dates"])>=2 or c["observed_sequences"]>1:
                if full not in prior or expected in prior:
                    ok=False;break
                recurring.append({"event_ids":list(alt),"physical_ids":list(expected),
                                  "dates":c["dates"],"observed_sequences":c["observed_sequences"]})
        if not ok:continue
        # Do not discard an earlier recurring path because the rolling
        # event DB may have dropped part of the original window.
        for old in detail["previous_v19_candidates"]:
            if len(old["dates"])<2 and old["observed_sequences"]<=1:continue
            if not any(c["event_ids"]==old["event_ids"] and c["directions"]==old["directions"]
                       and set(old["dates"])<=set(c["dates"]) and c["observed_sequences"]>=old["observed_sequences"] for c in cs):
                ok=False;break
        if not ok:continue
        eligible.append((main,recurring))
    if len(eligible)!=1:
        reason=("no_complete_mapped_path" if not any(c["physical_ids"] for c in cs)
                else "no_unique_supported_full_path")
        return None,reason,detail
    main,recurring=eligible[0]
    detail["recurring_subset_paths"]=recurring
    reason="exact_archived_full_path_with_recurring_subsets_review" if recurring else "unique_supported_full_path"
    return main,reason,detail

def test():
    def make(q,days=5):
        return [("bus","2",v,k,f"2026-12-{day:02d} 08:{i:02d}:00")
                for day in range(4,4+days) for i,(v,k) in enumerate([(q[0],"2")]+[(v,"1") for v in q[1:]])]
    row=(1,"L","S","a","d")
    p=defaultdict(lambda:defaultdict(set))
    p["L","S"]={"1":{"a"},"2":{"b"},"3":{"c"},"4":{"d"}}
    l=defaultdict(lambda:defaultdict(set));l["L"]=dict(p["L","S"])
    prior={("a","b","c","d")}
    c,why,_=assess(row,make("1234"),p,l,prior,{})
    assert c and c["physical_ids"]==["a","b","c","d"]
    p["L","T"]=dict(p["L","S"])
    assert assess(row,make("1234"),p,l,prior,{})[0] is None
    del p["L","T"]
    l["L"]["2"]={"b","x"}
    assert assess(row,make("1234"),p,l,prior,{})[0]
    assert assess(row,make("1234"),p,l,set(),{})[0] is None
    assert physical_options(("1","2","3","4"),{"1":{"a"},"2":{"b","x"},"3":{"c"},"4":{"d"}},l["L"],prior,"a","d")[0]==[("a","b","c","d")]
    assert not ordered_subset("1324","1234")
    assert not assess(row,make("1234",2),p,l,prior,{})[0]
    print("V23_TEST_OK",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    base=Path("/opt/busx-official-plans");reports=Path("/opt/busx-tianditu")
    p.add_argument("--input",type=Path,default=base/"route_dossiers_v22.sqlite3")
    p.add_argument("--output",type=Path,default=base/"route_dossiers_v23.sqlite3")
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--report",type=Path,default=reports/"v19-recovery.json")
    p.add_argument("--results",type=Path,default=reports/"v23-recovery.json")
    p.add_argument("--events",type=Path,default=Path("/opt/busx-core/data/city_events.db"))
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args();test()
    if a.self_test:return
    if a.output.exists() or a.results.exists() or len({x.resolve() for x in (a.input,a.output,a.legacy,a.report,a.results,a.events)})!=6:
        p.error("distinct new outputs required")
    report=json.loads(a.report.read_text())
    if report.get("publication")!="disabled" or report.get("targets")!=25:
        raise ValueError("unexpected report")
    selected=[r for r in report["results"] if r["id"] in TARGETS]
    if len(selected)!=17 or {r["id"] for r in selected}!=TARGETS:
        raise ValueError("unexpected target list")
    byid={r["id"]:r for r in selected}
    start,end=report["event_window"]
    if (start,end)!=("2026-12-04","2026-12-11"):
        raise ValueError("unexpected source window")
    created=False
    try:
        with closing(ro(a.input)) as src,closing(ro(a.legacy)) as legacy,closing(ro(a.events)) as events:
            src.execute("BEGIN");legacy.execute("BEGIN");events.execute("BEGIN")
            if src.execute("SELECT value FROM metadata WHERE key='publication'").fetchone()!=('"disabled"',):
                raise ValueError("unpublished input required")
            if src.execute("SELECT value FROM metadata WHERE key='repair_version'").fetchone()!=("22",):
                raise ValueError("V22 input required")
            marks=",".join("?" for _ in TARGETS);params=sorted(TARGETS)
            rows=src.execute("SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status,evidence FROM dossiers WHERE id IN ("+marks+") ORDER BY id",params).fetchall()
            if len(rows)!=17:raise ValueError("target missing")
            pairs,parents,_,_,_=relation_data(legacy,{r[1] for r in rows})
            cache={};chosen={}
            for row in rows:
                did,lid,seg,o,d,*rest=row
                rr=byid[did]
                if (lid,seg)!=(rr["line_id"],rr["segment_id"]):raise ValueError("identity mismatch")
                if lid not in cache:cache[lid]=event_rows(events,lid,start,end)
                info=json.loads(row[-1])
                prior={tuple(v) for v in info.get("path_sources",{}).values() if v}
                prior.update(tuple(v) for v in info.get("supplementary_path_candidates",{}).values() if v)
                chosen[did]=assess(row,cache[lid],pairs,parents,prior,rr["evidence"])
            wanted={s for c,_,_ in chosen.values() if c for s in c["physical_ids"]}
            names,coords,mn,mc,on,oc=collect(legacy,wanted)
            with a.output.open("xb"):pass
            created=True
            with closing(sqlite3.connect(a.output,uri=True)) as db:
                src.backup(db);db.execute("PRAGMA foreign_keys=ON")
                db.execute("ATTACH DATABASE ? AS original",(a.input.resolve().as_uri()+"?mode=ro",))
                results=[];counts=Counter()
                with db:
                    for did,lid,seg,o,d,name,origin,destination,status,raw in rows:
                        r=byid[did];c,reason,analysis=chosen[did]
                        if (lid,seg)!=(r["line_id"],r["segment_id"]):raise ValueError("report identity mismatch")
                        result={"id":did,"name":name,"segment_id":seg,"selection":reason,
                                "candidates":analysis["candidates"],"analysis":analysis}
                        issues={x[0] for x in db.execute("SELECT reason FROM pending WHERE dossier_id=?",(did,))}
                        if db.execute("SELECT 1 FROM stops WHERE dossier_id=?",(did,)).fetchone():
                            c=None;reason="existing_path_preserved"
                        elif "catalogue_retired" in issues:
                            c=None;reason="retired_review"
                        if c:
                            seq=tuple(c["physical_ids"]);dual=tuple(c["event_ids"])
                            if (seq[0],seq[-1])!=(o,d) or dual[0] not in analysis["origin_event_ids"] or dual[-1] not in analysis["destination_event_ids"]:
                                raise ValueError("endpoint mismatch")
                            info=json.loads(raw)
                            comparison="exact_prior_match" if list(seq) in analysis["prior_paths"] else "no_prior_path"
                            result["prior_comparison"]=comparison
                            result["prior_paths"]=analysis["prior_paths"]
                        if c:
                            stops=[];reviews=[];flags={"v23_observed_path_candidate_review"}
                            if len(analysis["prior_paths"])>1:flags.add("v23_alternative_historical_path_review")
                            if analysis.get("recurring_subset_paths"):flags.add("v23_recurring_subset_paths_review")
                            if c["fallback_parent_event_ids"] or c["ambiguous_exact_segment_ids"] or c["parent_conflicting_ids"]:
                                flags.add("v23_event_identity_review")
                            for i,(s,q) in enumerate(zip(seq,dual),1):
                                key=lid,seg,s
                                n,nreason=label(names[key],mn[s],on[s])
                                xy,xreason=location(coords[key],mc[s],oc[s])
                                endpoint=origin if i==1 else destination if i==len(seq) else None
                                if endpoint:
                                    if norm(endpoint) not in {norm(x) for x in names[key]|mn[s]|on[s]}:
                                        n=None;nreason="endpoint_label_unconfirmed"
                                    elif n and norm(n)!=norm(endpoint):flags.add("v23_endpoint_alias_review")
                                if n is None:flags.add("station_name_missing")
                                if not xy:flags.add("station_coordinate_review")
                                if nreason.endswith("_review"):flags.add("v23_station_name_variant_review")
                                if xreason.endswith("_review"):flags.add("v23_coordinate_variation_review")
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
                            info.update(status=status,issues=sorted(issues),v23_evidence={"selected":c,
                                "analysis":analysis,"prior_comparison":comparison,"prior_paths":result["prior_paths"],"metadata_reviews":reviews})
                            db.execute("UPDATE dossiers SET status=?,evidence=? WHERE id=?",(status,json.dumps(info,ensure_ascii=False),did))
                            db.execute("DELETE FROM pending WHERE dossier_id=?",(did,))
                            db.executemany("INSERT INTO pending(dossier_id,reason) VALUES(?,?)",((did,x) for x in sorted(issues)))
                            counts["stops_added"]+=len(stops)
                            counts["missing_names"]+=sum(s[3] is None for s in stops)
                            counts["missing_or_conflicting_coordinates"]+=sum(not json.loads(s[4]) for s in stops)
                            result.update(stations=len(stops),selected_path=c,metadata_reviews=reviews)
                        result["result"]=reason;results.append(result);counts[reason]+=1
                        print("V23",did,name,reason,"stations",result.get("stations",0),flush=True)
                    db.execute("INSERT OR REPLACE INTO metadata VALUES('repair_version','23')")
                    for table in ("dossiers","stops","pending","plans"):
                        key="id" if table=="dossiers" else "dossier_id"
                        where="" if table=="plans" else " WHERE "+key+" NOT IN ("+marks+")"
                        args=[] if table=="plans" else params+params
                        for left,right in (("main","original"),("original","main")):
                            sql=f"SELECT 1 FROM (SELECT * FROM {left}.{table}{where} EXCEPT SELECT * FROM {right}.{table}{where}) LIMIT 1"
                            if db.execute(sql,args).fetchone():raise ValueError("unexpected non-target change")
                    if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                        raise ValueError("integrity")
                summary={"targets":17,"counts":dict(counts),"publication":"disabled","event_window":[start,end],
                    "remaining_target_paths":17-counts["restored_candidate"]-counts["path_restored_metadata_review"],
                    "remaining_all_dossiers_without_stops":db.execute("SELECT count(*) FROM dossiers WHERE NOT EXISTS(SELECT 1 FROM stops WHERE dossier_id=dossiers.id)").fetchone()[0],
                    "results":results}
        with a.results.open("x",encoding="utf8") as f:json.dump(summary,f,ensure_ascii=False,indent=2)
        print(json.dumps({k:v for k,v in summary.items() if k!="results"},ensure_ascii=False))
        print("ROUTE_DOSSIER_V23_OK",a.output,a.results)
    except BaseException:
        if created:a.output.unlink(missing_ok=True)
        raise

if __name__=="__main__":main()
