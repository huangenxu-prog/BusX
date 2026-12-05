"""Read-only evidence plan; no upstream access or approval changes."""
import argparse
import json
import sqlite3
from pathlib import Path
from collections import Counter,defaultdict
from contextlib import closing
from busx_fusion import norm,route_name
from busx_detail import validate
from busx_govern import govern

def plan(c):
    missing={r[0]:r[1:] for r in c.execute("""SELECT s.id,s.official_id,l.name
        FROM busx_segments s JOIN busx_lines l ON s.line_id=l.id
        WHERE NOT EXISTS(SELECT 1 FROM busx_route_stops p WHERE p.segment_id=s.id)""")}
    report=govern(c)
    known={r[0] for r in c.execute("SELECT line_id FROM realtime_lines")}
    by_name=defaultdict(set)
    for sid,name in c.execute("SELECT line_id,name FROM realtime_lines"):
        by_name[route_name(name)].add(sid)
    cached={}
    invalid={}
    for sid,raw in c.execute("SELECT realtime_line_id,payload FROM verified_routes"):
        try: cached[sid]=validate(sid,json.loads(raw))
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as e:
            invalid[sid]=str(e)
    mapping=defaultdict(set)
    inverse=defaultdict(set)
    for oid,source,status in c.execute("SELECT official_segment_id,realtime_line_id,status FROM line_mapping"):
        if source in known and status=="candidate":
            mapping[oid].add(source)
            inverse[source].add(oid)
    station=defaultdict(list)
    for oid,bid,name in c.execute("SELECT official_id,id,name FROM busx_stations"):
        station[oid].append((bid,norm(name)))
    groups=defaultdict(lambda:defaultdict(set))
    for oid,raw in c.execute("SELECT segment_id,payload FROM official_relations"):
        try:
            r=json.loads(raw); n=int(str(r["station_number"]))
            if 1<=n<999:
                groups[oid][n].add((str(r.get("station_id") or ""),norm(r.get("station_name"))))
        except (ValueError,TypeError,KeyError,AttributeError): continue
    rows=[]
    for r in report["segments"]:
        sid=r["segment_id"]
        if sid not in missing: continue
        oid,name=missing[sid]
        considered=r.get("details_considered",[])
        reasons=r.get("reasons",[])
        group=("B" if considered else "A") if "no_unique_detail" in reasons else "other"
        exact=sorted(mapping[oid])
        same_name=sorted(by_name[route_name(name)])
        row=dict(segment_id=sid,official_id=oid,name=name,group=group,reasons=reasons,
                 candidate_ids=exact,name_candidate_ids=same_name,diagnostics=[])
        for source in sorted(set(considered)| (set(exact+same_name)&set(cached))):
            if source not in cached: continue
            d=cached[source]
            stops=[s for s in d["stations"] if str(s["order"])!="999"]
            opts=groups[oid]
            issues=[]
            for s in stops:
                pos=int(s["order"]); label=norm(s["sn"])
                options=sorted(opts.get(pos,set()))
                matches=[o for o in options if o[1]==label]
                valid=[o for o in matches if o[0] not in ("","0","999") and station[o[0]]==[("2026"+o[0],label)]]
                if len(matches)!=1 or len(valid)!=1:
                    issues.append(dict(position=pos,source_name=s["sn"],source_station_id=s["sId"],
                        reason="no_name_match" if not matches else "ambiguous_name" if len(matches)>1 else "station_identity",
                        official_options=options))
            row["diagnostics"].append(dict(source_id=source,source_count=len(stops),
                official_positions=len(opts),special_count=len(d["stations"])-len(stops),
                issue_count=len(issues),first_issues=issues[:3]))
        if group!="A": status="offline_review"
        elif len(exact)==1 and len(inverse[exact[0]])==1:
            source=exact[0]
            status="cached_review" if source in cached else "invalid_cached_review" if source in invalid else "detail_needed"
        elif exact: status="ambiguous_mapping"
        elif same_name: status="name_only_review"
        else: status="no_candidate"
        row["status"]=status
        rows.append(row)
    rows.sort(key=lambda r:r["segment_id"])
    return dict(missing_segments=len(missing),groups=dict(Counter(r["group"] for r in rows)),
        queue_counts=dict(Counter(r["status"] for r in rows)),cached_details=len(cached),
        invalid_details=invalid,rows=rows)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,type=Path)
    p.add_argument("--report",required=True,type=Path)
    a=p.parse_args()
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        result=plan(c)
    with a.report.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k!="rows"},ensure_ascii=False,indent=2))
    print("B_GROUP:",json.dumps([r for r in result["rows"] if r["group"]=="B"],ensure_ascii=False))
    print("FIRST_BATCH:",json.dumps([r for r in result["rows"] if r["status"]=="detail_needed"][:10],ensure_ascii=False))
    print("REPORT:",a.report)

if __name__=="__main__":
    main()
