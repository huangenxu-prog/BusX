"""Preview active direction path repairs, using exact official identities only."""
import argparse
import json
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from active_direction_quality import ro, norm, xy

def propose(legacy,dossier,report):
    result=[]
    stations=defaultdict(list)
    for sid,oid,name,lat,lon in legacy.execute("SELECT id,official_id,name,latitude,longitude FROM busx_stations"):
        stations[str(oid)].append((sid,name,lat,lon))
    owners=defaultdict(set)
    relations=defaultdict(lambda:defaultdict(lambda:defaultdict(set)))
    for oid,raw in legacy.execute("SELECT segment_id,payload FROM official_relations"):
        r=json.loads(raw)
        line,seg,st=(str(r.get(k) or "") for k in ("line_id","segmentid","station_id"))
        if not line or not seg or not st or seg!=str(oid):continue
        owners[seg].add(line)
        for field in ("station_number","station_dual_order"):
            try:p=int(r.get(field))
            except (TypeError,ValueError):continue
            if 1<=p<999:relations[line,seg][field][p].add(st)
    for item in report["directions"]:
        if item["flags"]["catalogue_path"]:continue
        sid=item["segment_id"]; line=str(item["official_line_id"]); seg=str(item["official_segment_id"])
        entry={"segment_id":sid,"name":item["name"],"origin":item["origin"],"destination":item["destination"]}
        row=legacy.execute("""SELECT l.official_id,s.official_id,s.start_name,s.end_name FROM busx_segments s
            JOIN busx_lines l ON l.id=s.line_id WHERE s.id=?""",(sid,)).fetchone()
        if not row or tuple(map(str,row[:2]))!=(line,seg) or tuple(row[2:])!=(item["origin"],item["destination"]):
            entry["status"]="identity_changed"
        elif legacy.execute("SELECT 1 FROM busx_route_stops WHERE segment_id=?",(sid,)).fetchone():
            entry["status"]="existing_partial_or_conflicting_path"
        elif owners[seg]!={line}:
            entry["status"]="official_relation_owner_unresolved"
        else:
            paths={}
            for field,positions in relations[line,seg].items():
                if len(positions)>=2 and sorted(positions)==list(range(1,len(positions)+1)) and all(len(v)==1 for v in positions.values()):
                    paths[field]=tuple(next(iter(positions[p])) for p in sorted(positions))
            matching={}
            for field,seq in paths.items():
                if any(len(stations[x])!=1 for x in seq):continue
                if not all(stations[x][0][1] and xy(*stations[x][0][2:]) for x in seq):continue
                if norm(stations[seq[0]][0][1])!=norm(item["origin"]) or norm(stations[seq[-1]][0][1])!=norm(item["destination"]):continue
                matching[field]=seq
            archive=set()
            for did,o,d in dossier.execute("SELECT id,origin_code,destination_code FROM dossiers WHERE line_id=? AND segment_id=?",(line,seg)):
                stops=dossier.execute("SELECT position,station_id FROM stops WHERE dossier_id=? ORDER BY position",(did,)).fetchall()
                if len(stops)>=2 and [p for p,_ in stops]==list(range(1,len(stops)+1)) and str(o)==str(stops[0][1]) and str(d)==str(stops[-1][1]):
                    archive.add(tuple(str(s) for _,s in stops))
            sequences=set(matching.values())
            entry.update(official_path_lengths={k:len(v) for k,v in matching.items()},archive_path_lengths=sorted(map(len,archive)))
            if len(sequences)==1:
                seq=next(iter(sequences))
                # A second archive match is corroboration, not independent proof of freshness.
                entry["status"]="candidate_corroborated" if seq in archive or len(matching)==2 else "candidate_single_official_order"
                entry["stops"]=[{"position":i,"station_id":stations[x][0][0],"official_station_id":x,"name":stations[x][0][1]} for i,x in enumerate(seq,1)]
            elif len(sequences)>1:entry["status"]="official_path_conflict"
            else:entry["status"]="no_complete_current_official_path"
        result.append(entry)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--legacy",type=Path,default=Path("/opt/busx-fusion/busx_staging.sqlite3"))
    p.add_argument("--dossier",type=Path,default=Path("/opt/busx-official-plans/route_dossiers_v13.sqlite3"))
    a=p.parse_args()
    if a.output.exists() or a.output.suffix!=".json":p.error("new JSON output required")
    report=json.loads(a.audit.read_text())
    with closing(ro(a.legacy)) as l,closing(ro(a.dossier)) as d:
        rows=propose(l,d,report)
    summary={"directions":len(rows),"counts":dict(Counter(x["status"] for x in rows)),"publication":"disabled"}
    with a.output.open("x",encoding="utf-8") as f:json.dump({"summary":summary,"directions":rows},f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print("ACTIVE_PATH_PREVIEW_OK",a.output)

if __name__=="__main__":main()
