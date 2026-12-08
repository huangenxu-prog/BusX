"""Bounded official relation gateway probe. No live database writes.
Test, never assume, support for line_id/segmentid filters.
Use the existing locally configured sync.py adapter; never log credentials.
"""
import argparse
import ast
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

COUNT_API="biz06003059gjcxlzdgx"
API=COUNT_API+"fy"


def adapter(source):
    # Same adapter extraction convention as core/collect_events.py.
    tree=ast.parse((source/"sync.py").read_text())
    tree.body=[n for n in tree.body if isinstance(n,(ast.Import,ast.ImportFrom,ast.Assign,ast.AnnAssign,ast.FunctionDef))]
    sys.path.insert(0,str(source))
    os.chdir(source)
    ns={"__name__":"relation_probe","__file__":str(source/"sync.py")}
    exec(compile(tree,str(source/"sync.py"),"exec"),ns)
    return ns["call"]


def pair(r):
    return (str(r.get("line_id") or "").strip(),str(r.get("segmentid") or "").strip())


def records(result):
    if isinstance(result,list) and all(isinstance(r,dict) for r in result):return result
    raise ValueError("unexpected adapter result shape")


def probe(call,targets):
    results=[];baseline=None
    total=None
    try:
        count=call(COUNT_API)
        total=int(count["count"])
        if total<0:raise ValueError("invalid count")
        print(json.dumps({"mode":"count","total_rows":total,"pages_at_100":(total+99)//100}),flush=True)
    except Exception as exc:
        print(json.dumps({"mode":"count","error_type":type(exc).__name__}),flush=True)
    time.sleep(5)
    requests=[("baseline",None,{"pageNum":"1","pageSize":"100"})]
    for lid,seg in targets:
        requests.append(("pair_filter",(lid,seg),{"pageNum":"1","pageSize":"100","line_id":lid,"segmentid":seg}))
    for i,(mode,target,params) in enumerate(requests):
        if i:time.sleep(5)
        try:
            raw=call(API,params)
            if not isinstance(raw,list):
                raise ValueError("pagination did not return list")
            raw_keys=sorted(raw[0]) if raw and isinstance(raw[0],dict) else []
            rows=[{str(k).lower():v for k,v in row.items()} for row in records(raw)]
            if rows and not {"line_id","segmentid","station_id","station_number"}.issubset(rows[0]):
                result={"mode":mode,"target":target,"rows":len(rows),"raw_field_names":raw_keys,"error":"unexpected current relation schema"}
                results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
                if mode=="baseline":break
                continue
            pairs=Counter(pair(r) for r in rows)
            result={"mode":mode,"target":target,"rows":len(rows),
                    "field_names":raw_keys,
                    "returned_pairs":[[list(k),v] for k,v in pairs.most_common(12)]}
            if mode=="baseline":
                baseline=rows
            else:
                matching=[r for r in rows if pair(r)==target]
                result.update(matching_rows=len(matching),all_rows_match=bool(rows) and len(rows)==len(matching),
                    same_as_baseline=rows==baseline,
                    targeted_rows=matching)
            results.append(result)
            print(json.dumps({k:v for k,v in result.items() if k!="targeted_rows"},ensure_ascii=False),flush=True)
        except Exception as exc:
            results.append({"mode":mode,"target":target,"error_type":type(exc).__name__})
            print(json.dumps(results[-1],ensure_ascii=False),flush=True)
            # Do not repeatedly hit an unavailable endpoint.
            if mode=="baseline":break
    probes=[r for r in results if r.get("mode")=="pair_filter"]
    supported=len(probes)==len(targets) and all(r.get("all_rows_match") and not r.get("same_as_baseline") for r in probes)
    return {"interface":API,"filter_behavior":"observed_on_test_pages" if supported else "not_established",
            "total_rows":total,"complete_target_coverage":False,"results":results}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("source","worklist","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    source=a.source.resolve(strict=True);out=a.output.resolve()
    if out.exists() or source==out or source in out.parents:p.error("new isolated output required")
    rows=json.loads(a.worklist.read_text())["remaining"]
    keys=Counter((str(r["line_id"]),str(r["segment_id"])) for r in rows if r["reason"]=="no_complete_official_path")
    targets=[]
    for (lid,seg),n in keys.most_common():
        if not lid or not seg or any(x[0]==lid for x in targets):continue
        targets.append((lid,seg))
        if len(targets)==2:break
    if len(targets)!=2:p.error("two distinct target parent IDs required")
    result=probe(adapter(source),targets)
    with out.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({"filter_behavior":result["filter_behavior"],"output":str(out)},ensure_ascii=False))
    print("RELATION_PROBE_FINISHED",flush=True)


if __name__=="__main__":main()
