"""Build an isolated operational dossier database, not a production catalogue.

Only exact official line/segment pairs are joined. Historical paths require
complete physical ID and dual-order evidence. Conflicts are not published.
"""
import argparse
import json
import sqlite3
import datetime as dt
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_route_dossier import ident, ro
from busx_route_dossier_v2 import interval
from busx_route_dossier_v3 import collect
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent / 'core'))
from business_http import latest
from business_query import metadata


def history_paths(c, relations):
    by_line=defaultdict(list)
    for (lid,seg),rows in relations.items():
        pairs={(p,q,s) for p,q,s in rows if p is not None and q is not None}
        if pairs:
            by_line[lid].append((seg,pairs))
    by_direction=defaultdict(list)
    for did,p,dual,st in c.execute("""
        SELECT direction_id,position,event_station_id,physical_source_id
        FROM stops ORDER BY direction_id,position
    """):
        try:q=int(dual)
        except (ValueError,TypeError):q=None
        by_direction[did].append((p,q,ident(st)))
    counts=Counter(dict(c.execute("SELECT direction_id,count(*) FROM journeys GROUP BY direction_id")))
    result=defaultdict(list)
    for did,lid in c.execute("SELECT id,official_id FROM directions"):
        seq=by_direction[did]
        if len(seq)<2 or [p for p,_,_ in seq]!=list(range(1,len(seq)+1)) or any(q is None or not s for _,q,s in seq):
            continue
        matches=[seg for seg,rows in by_line[ident(lid)] if all(t in rows for t in seq)]
        if len(matches)==1 and counts[did]>0:
            result[ident(lid),matches[0]].append((did,tuple(s for _,_,s in seq),counts[did]))
    return result


def choose_path(m, historical):
    e=m["official_enrichment"]
    sources={k:tuple(v) for k,v in m["path_evidence"].items()}
    sources.update({"raw:"+k:tuple(v) for k,v in e["raw_path_candidates"].items()})
    if m["stops"]:
        sources["v2_selected"]=tuple(s["station_id"] for s in m["stops"])
    obs={}
    for did,full,count in historical:
        seq=interval(full,m["origin_code"],m["destination_code"])
        if seq:
            sources["historical:"+did]=seq
            obs[did]=count
    paths=set(sources.values())
    return (next(iter(paths)) if len(paths)==1 else None),sources,obs


def materialize(data,c,hist):
    routes,owners,relations,labels=collect(c)
    history=history_paths(hist,relations)
    stations=defaultdict(set)
    coords=defaultdict(set)
    for oid,n,lat,lon in c.execute("SELECT official_id,name,latitude,longitude FROM busx_stations"):
        st=ident(oid)
        if not st:continue
        if n:stations[st].add(str(n).strip())
        try:
            xy=(float(lat),float(lon))
            if 29<=xy[0]<=31 and 119<=xy[1]<=122:coords[st].add(xy)
        except (TypeError,ValueError):pass
    def label(st):
        values=stations[st]
        return next(iter(values)) if len(values)==1 else None
    result=[]
    for m in data["modes"]:
        key=(m["line_id"],m["segment_id"])
        e=m["official_enrichment"]
        raw_name=e["candidate_line_name"]
        name=m["line_name"]
        issues=[]
        name_source="existing_catalogue" if name else None
        if raw_name and not name:
            name=raw_name;name_source="exact_official_pair_candidate"
        elif raw_name and name and raw_name!=name:
            issues.append("line_name_conflict")
        if not name:issues.append("line_name_missing")
        if len(e["raw_name_candidates"])>1:issues.append("multiple_raw_line_names")
        if len(owners[key[1]])>1:issues.append("shared_segment_identifier")
        if not e["exact_raw_line"]:issues.append("official_line_pair_not_confirmed")
        if not e["exact_raw_relation"]:issues.append("official_relation_pair_not_confirmed")
        origin=label(m["origin_code"])
        destination=label(m["destination_code"])
        if not origin or not destination:issues.append("endpoint_name_missing")
        selected,sources,observed=choose_path(m,history.get(key,[]))
        if not selected:issues.append("path_conflict" if sources else "path_missing")
        stops=[{"position":i,"station_id":s,"name":label(s),
                "relation_name_candidates":sorted(labels[s]),
                "coordinates":sorted(coords[s])}
               for i,s in enumerate(selected or (),1)]
        if any(not s["name"] for s in stops):issues.append("station_name_missing")
        if any(len(s["coordinates"])!=1 for s in stops):issues.append("station_coordinate_review")
        if "catalogue_retired" in m["review_reasons"]:issues.append("catalogue_retired")
        if "relation_owner_conflict" in m["review_reasons"]:issues.append("relation_owner_conflict")
        if not m["catalogue_segment_id"]:issues.append("catalogue_identity_review")
        daily=m["daily"]
        if any(d["records"]!=len(d["departures"]) for d in daily.values()):
            issues.append("invalid_or_missing_departures")
        complete=bool(name and origin and destination and stops and all(s["name"] for s in stops)
                      and "invalid_or_missing_departures" not in issues)
        status="incomplete"
        if complete:status="filled_needs_review" if issues else "archive_filled"
        result.append({"line_id":key[0],"segment_id":key[1],"line_name":name,
             "name_source":name_source,"origin_code":m["origin_code"],"destination_code":m["destination_code"],
             "origin_name":origin,"destination_name":destination,"stops":stops,"daily":daily,
             "status":status,"issues":sorted(set(issues)),"path_sources":{k:list(v) for k,v in sources.items()},
             "historical_journey_candidates":observed,"previous_status":m["status"],
             "catalogue_segment_id":m["catalogue_segment_id"]})
    return result


SCHEMA="""
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE dossiers(id INTEGER PRIMARY KEY,line_id TEXT NOT NULL,segment_id TEXT NOT NULL,
    origin_code TEXT NOT NULL,destination_code TEXT NOT NULL,line_name TEXT,
    origin_name TEXT,destination_name TEXT,status TEXT NOT NULL,evidence TEXT NOT NULL,
    UNIQUE(line_id,segment_id,origin_code,destination_code));
CREATE TABLE stops(dossier_id INTEGER REFERENCES dossiers(id),position INTEGER,station_id TEXT,
    name TEXT,coordinates TEXT NOT NULL,PRIMARY KEY(dossier_id,position));
CREATE TABLE plans(dossier_id INTEGER REFERENCES dossiers(id),service_date TEXT,ordinal INTEGER,
    departure TEXT NOT NULL,PRIMARY KEY(dossier_id,service_date,ordinal));
CREATE TABLE pending(dossier_id INTEGER REFERENCES dossiers(id),reason TEXT,
    PRIMARY KEY(dossier_id,reason));
CREATE INDEX station_lookup ON stops(station_id);
CREATE INDEX route_lookup ON dossiers(line_id,segment_id);
"""


def save(path,rows,window,meta):
    # Reserve output exclusively; a failed run leaves no partial DB.
    with path.open("xb"):pass
    try:
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            with db:
                for k,v in {"publication":"disabled","window":window,"history_snapshot":meta}.items():
                    db.execute("INSERT INTO metadata VALUES(?,?)",(k,json.dumps(v,ensure_ascii=False)))
                for i,m in enumerate(rows,1):
                    db.execute("INSERT INTO dossiers VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (i,m["line_id"],m["segment_id"],m["origin_code"],m["destination_code"],
                         m["line_name"],m["origin_name"],m["destination_name"],m["status"],
                         json.dumps({k:v for k,v in m.items() if k not in ("stops","daily")},ensure_ascii=False)))
                    db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",
                        ((i,s["position"],s["station_id"],s["name"],json.dumps(s["coordinates"])) for s in m["stops"]))
                    db.executemany("INSERT INTO plans VALUES(?,?,?,?)",
                        ((i,day,n,t) for day,d in m["daily"].items() for n,t in enumerate(d["departures"],1)))
                    db.executemany("INSERT INTO pending VALUES(?,?)",((i,r) for r in m["issues"]))
                if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("dossier database integrity failed")
                n=db.execute("SELECT count(*) FROM plans").fetchone()[0]
        return n
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def self_test():
    m={"path_evidence":{},"stops":[],"official_enrichment":{"raw_path_candidates":{}},
       "origin_code":"a","destination_code":"c"}
    assert choose_path(m,[("d",("a","b","c"),2)])[0]==("a","b","c")
    assert choose_path(m,[("d",("a","b","c"),2),("e",("a","x","c"),3)])[0] is None
    assert choose_path(m,[("d",("c","b","a"),2)])[0] is None
    assert choose_path(m,[("d",("a","b","a","c"),2)])[0] is None


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("legacy","input","business","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    self_test()
    data=json.loads(a.input.read_text())
    if data.get("publication")!="disabled" or not data.get("modes"):raise ValueError("unpublished v3 input required")
    if a.output.exists():raise ValueError("new output required")
    path,pointer=latest(a.business)
    with closing(ro(a.legacy)) as c,closing(ro(path)) as hist:
        c.execute("BEGIN");hist.execute("BEGIN")
        meta=metadata(hist)
        if any(meta.get(k)!=pointer.get(k) for k in ("start","end_exclusive","line_snapshot","relation_snapshot","counts")):
            raise ValueError("history snapshot mismatch")
        rows=materialize(data,c,hist)
    actual=save(a.output,rows,data["date_window"],pointer["run_id"])
    summary={"dossiers":len(rows),"status":dict(Counter(m["status"] for m in rows)),
        "names_filled":sum(bool(m["line_name"]) for m in rows),
        "endpoints_filled":sum(bool(m["origin_name"] and m["destination_name"]) for m in rows),
        "paths_filled":sum(bool(m["stops"]) for m in rows),
        "all_stop_names_filled":sum(bool(m["stops"] and all(s["name"] for s in m["stops"])) for m in rows),
        "historical_path_support":sum(bool(m["historical_journey_candidates"]) for m in rows),
        "planned_records_source":sum(d["records"] for m in rows for d in m["daily"].values()),
        "planned_records_materialized":actual,
        "pending":dict(Counter(r for m in rows for r in m["issues"]))}
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    for m in rows:
        if (m["line_id"],m["segment_id"])==("26","116445"):
            print(json.dumps({"name":m["line_name"],"from":m["origin_name"],"to":m["destination_name"],
                "stops":len(m["stops"]),"paths":{k:len(v) for k,v in m["path_sources"].items()},
                "issues":m["issues"]},ensure_ascii=False))
    print("ROUTE_DOSSIER_V4_OK",a.output)


if __name__=="__main__":
    main()
