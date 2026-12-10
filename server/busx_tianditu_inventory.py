"""Read-only government bus catalogue and route dossier gap inventory."""
import argparse
import collections
import json
import math
import pathlib
import sqlite3
from contextlib import closing

def ro(p):
    return sqlite3.connect(pathlib.Path(p).resolve(strict=True).as_uri()+"?mode=ro",uri=True)

def present(x):
    return x is not None and str(x).strip() not in ("","0","999")

def coord(raw):
    try:
        v=json.loads(raw or "[]")
        if not isinstance(v,list):return "invalid"
        if not v:return "missing"
        pairs=set()
        for p in v:
            if not isinstance(p,list) or len(p)!=2:return "invalid"
            lat,lon=map(float,p)
            if not (math.isfinite(lat) and math.isfinite(lon) and 29<=lat<=31 and 119<=lon<=122):return "invalid"
            pairs.add((lat,lon))
        return "ok" if len(pairs)==1 else "conflict"
    except (TypeError,ValueError):return "invalid"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalogue",required=True)
    p.add_argument("--dossier",required=True)
    p.add_argument("--output",required=True,type=pathlib.Path)
    a=p.parse_args()
    if a.output.exists():p.error("new output file required")
    with closing(ro(a.catalogue)) as c,closing(ro(a.dossier)) as d:
        c.execute("BEGIN");d.execute("BEGIN")
        tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        retired={x[0] for x in c.execute("SELECT id FROM busx_retired_segments")} if "busx_retired_segments" in tables else set()
        cat=c.execute("""SELECT s.id,l.official_id,s.official_id,l.name,s.start_name,s.end_name
                         FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id""").fetchall()
        pairs={(str(l),str(s)) for i,l,s,*_ in cat if i not in retired and present(l) and present(s)}
        summary={"catalogue_line_ids":len({l for l,s in pairs}),
                 "catalogue_line_segment_pairs":len(pairs),
                 "catalogue_rows":len(cat),"retired_catalogue_rows":sum(r[0] in retired for r in cat),
                 "catalogue_station_ids":len({str(x[0]) for x in c.execute("SELECT official_id FROM busx_stations") if present(x[0])})}
        pending=collections.defaultdict(set)
        for i,r in d.execute("SELECT dossier_id,reason FROM pending"):pending[i].add(r)
        stops=collections.defaultdict(list)
        for i,pos,sid,name,xy in d.execute("SELECT dossier_id,position,station_id,name,coordinates FROM stops ORDER BY dossier_id,position"):
            stops[i].append((pos,sid,name,xy))
        rows=d.execute("SELECT id,line_id,segment_id,origin_code,destination_code,line_name,origin_name,destination_name,status FROM dossiers ORDER BY id").fetchall()
        archive_pairs={(str(r[1]),str(r[2])) for r in rows if present(r[1]) and present(r[2])}
        summary.update(archive_dossiers=len(rows),archive_line_ids=len({l for l,s in archive_pairs}),archive_line_segment_pairs=len(archive_pairs),catalogue_pairs_without_archive=len(pairs-archive_pairs))
        gaps=[];counts=collections.Counter();coordinate_counts=collections.Counter();eligible=set()
        for i,l,s,o,z,name,start,end,status in rows:
            if "catalogue_retired" in pending[i]:
                counts["retired_dossiers"]+=1;continue
            ss=stops[i];flags=[]
            if not present(name):flags.append("line_name_missing")
            if not present(start) or not present(end):flags.append("endpoint_name_missing")
            if not ss:flags.append("path_missing")
            elif len(ss)<2 or [x[0] for x in ss]!=list(range(ss[0][0],ss[0][0]+len(ss))) or not all(present(x[1]) for x in ss) or str(ss[0][1])!=str(o) or str(ss[-1][1])!=str(z):flags.append("path_review")
            if any(not present(x[2]) for x in ss):flags.append("station_name_missing")
            xy=collections.Counter(coord(x[3]) for x in ss);coordinate_counts.update(xy)
            for k in ("missing","invalid","conflict"):
                if xy[k]:flags.append("station_coordinates_"+k)
            if flags:
                counts.update(flags);counts["dossiers_with_gaps"]+=1
                if present(name) and present(start) and present(end):eligible.add(str(name))
                gaps.append(dict(dossier_id=i,line_id=l,segment_id=s,origin_code=o,destination_code=z,line_name=name,origin_name=start,destination_name=end,flags=flags,existing_stop_count=len(ss),coordinate_counts=dict(xy),pending=sorted(pending[i]),status=status))
            else:counts["no_detected_structural_gap"]+=1
        summary.update(gap_counts=dict(counts),station_coordinate_occurrences=dict(coordinate_counts),search_names_for_gaps=len(eligible),publication="unchanged")
        unmatched=[dict(line_id=l,segment_id=s,line_name=n,origin_name=o,destination_name=z) for i,l,s,n,o,z in cat if i not in retired and (str(l),str(s)) in pairs-archive_pairs]
    with a.output.open("x",encoding="utf8") as f:json.dump(dict(summary=summary,gaps=gaps,catalogue_without_archive=unmatched),f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print("GAP_REPORT",a.output)

if __name__=="__main__":main()
