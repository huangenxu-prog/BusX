"""Materialize a separate, read-only candidate business catalogue from a single analysis run.

No live publication, timetable promises, or cross-provider ID equivalence.
Event type/vehicle semantics and completeness are still unverified.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sqlite3
import tempfile
from collections import defaultdict,Counter
from contextlib import closing
from pathlib import Path
from paths import paths
from analyze import atomic_json
from reconcile import norm

SCHEMA="""
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE directions(id TEXT PRIMARY KEY,official_id TEXT NOT NULL,
 label TEXT NOT NULL,origin TEXT NOT NULL,destination TEXT NOT NULL,
 event_direction TEXT NOT NULL,method TEXT NOT NULL);
CREATE TABLE stops(direction_id TEXT NOT NULL REFERENCES directions(id),
 position INTEGER NOT NULL,event_station_id TEXT NOT NULL,physical_source_id TEXT NOT NULL,
 label TEXT NOT NULL,PRIMARY KEY(direction_id,position));
CREATE TABLE route_labels(direction_id TEXT NOT NULL REFERENCES directions(id),
 label TEXT NOT NULL,PRIMARY KEY(direction_id,label));
CREATE INDEX route_label_lookup ON route_labels(label,direction_id);
CREATE TABLE stop_labels(direction_id TEXT NOT NULL,position INTEGER NOT NULL,label TEXT NOT NULL,
 PRIMARY KEY(direction_id,position,label),FOREIGN KEY(direction_id,position) REFERENCES stops(direction_id,position));
CREATE TABLE journeys(id TEXT PRIMARY KEY,direction_id TEXT NOT NULL REFERENCES directions(id),
 sample_date TEXT NOT NULL,departure_at TEXT NOT NULL);
CREATE TABLE observations(journey_id TEXT NOT NULL REFERENCES journeys(id),
 position INTEGER NOT NULL,observed_at TEXT NOT NULL,event_type TEXT NOT NULL,
 PRIMARY KEY(journey_id,position));
CREATE INDEX journey_date ON journeys(direction_id,sample_date,departure_at);
CREATE INDEX stop_identity ON stops(physical_source_id,direction_id);
"""

def stable_id(*parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def target(row):
    return tuple(row[k] for k in ("official_id","origin","destination"))

def key(lid,j):
    return (lid,j["vehicle"],j["direction"],tuple(j["evidence"][0]))

def display(names,endpoint=None):
    """Deterministic display only; no assertion of current official name."""
    if not names:return None
    if endpoint is not None:
        names={n for n in names if norm(n)==norm(endpoint)}
        if not names:return None
    return sorted(names,key=lambda n:(len(n),n))[0]

def build(c,stage,base,recovery):
    if base.get("status")!="candidate_only" or recovery.get("status")!="recovery_candidate_only":
        raise ValueError("candidate reports required")
    for k in ("start","end_exclusive","line_snapshot","relation_snapshot","observed_event_bounds"):
        if base[k]!=recovery[k]:raise ValueError("report mismatch: "+k)
    for kind in ("line","relation"):
        row=stage.execute("SELECT digest FROM active_snapshots WHERE kind=?",(kind+"s",)).fetchone()
        if not row or row[0]!=base[kind+"_snapshot"]:raise ValueError("stage mismatch")
    if "ambiguous_claim_keys" not in recovery:raise ValueError("regenerate recovery report with exact conflict keys")
    banned={(k[0],k[1],k[2],tuple(k[3])) for k in recovery["ambiguous_claim_keys"]}
    if len(banned)!=recovery["counts"].get("ambiguous_event_keys",0):raise ValueError("conflict count mismatch")
    c.execute("PRAGMA foreign_keys=ON")
    c.executescript(SCHEMA)
    counts=Counter()
    recovered={target(r):r for r in recovery["directions"]}
    if len(recovered)!=len(recovery["directions"]):raise ValueError("duplicate recovery targets")
    begin,end=base["start"],base["end_exclusive"]
    if not 1<=(dt.date.fromisoformat(end)-dt.date.fromisoformat(begin)).days<=7:raise ValueError("invalid window")
    # Snapshot-specific source labels; do not resolve aliases by name or proximity.
    labels=defaultdict(set)
    for lid,o,d,label in stage.execute("SELECT official_id,origin,destination,label FROM route_endpoints WHERE digest=?",(base["line_snapshot"],)):
        labels[lid,o,d].add(label)
    station_labels=defaultdict(set)
    for lid,seg,pos,sid,pid,label in stage.execute("SELECT official_id,segment_id,position,event_station_id,physical_source_id,label FROM station_observations WHERE digest=?",(base["relation_snapshot"],)):
        try:pos=int(pos)
        except (TypeError,ValueError):continue
        station_labels[lid,seg,pos,sid,pid].add(label)
    prepared=[]
    claims=defaultdict(set)
    for row in base["directions"]:
        lid,o,d=target(row)
        route_names=labels[lid,o,d]
        if not route_names:
            counts["missing_line_label"]+=1;continue
        choices=[]
        if row["status"]=="candidate":
            options=paths(stage,lid,o,d)
            sequences={tuple((s["event_station_id"],s["physical_source_id"]) for s in p["stops"]) for p in options}
            if len(sequences)!=1:
                counts["ambiguous_static_path"]+=1;continue
            identities=next(iter(sequences))
            aliases=tuple({p["stops"][i]["label"] for p in options} for i in range(len(identities)))
            seq=tuple((sid,pid,display(names,o if i==0 else d if i==len(identities)-1 else None))
                      for i,((sid,pid),names) in enumerate(zip(identities,aliases)))
            for direction in sorted({j["direction"] for j in row["journeys"]}):
                choices.append((direction,seq,[j for j in row["journeys"] if j["direction"]==direction],"strict",aliases))
        elif row["status"]=="missing_path":
            r=recovered.get((lid,o,d),{})
            if r.get("status")!="unique_candidate" or len(r.get("paths",[]))!=1:continue
            p=r["paths"][0]; seq=[]; aliases=[]
            segments={seg for j in p["journeys"] for seg in j.get("segments",[])}
            for i,(sid,pid) in enumerate(p["stations"],1):
                names=set().union(*(station_labels[lid,seg,i,sid,pid] for seg in segments))
                chosen=display(names,o if i==1 else d if i==len(p["stations"]) else None)
                if not chosen:break
                seq.append((sid,pid,chosen));aliases.append(names)
            if len(seq)!=len(p["stations"]):
                counts["missing_or_mismatched_station_label"]+=1;continue
            choices.append((p["direction"],tuple(seq),p["journeys"],"recovered",tuple(aliases)))
        for direction,seq,journeys,method,aliases in choices:
            if direction not in ("1","2") or len(seq)<2 or any(not all(s) for s in seq) or len({s[0] for s in seq})!=len(seq):
                counts["invalid_path"]+=1;continue
            if norm(seq[0][2])!=norm(o) or norm(seq[-1][2])!=norm(d):
                counts["endpoint_mismatch"]+=1;continue
            did=stable_id(lid,o,d,direction,tuple((s[0],s[1]) for s in seq))
            valid={}
            for j in journeys:
                k=key(lid,j)
                if k in banned:
                    counts["conflict_excluded"]+=1;continue
                ev=j["evidence"]
                try:
                    times=[dt.datetime.fromisoformat(e[0]) for e in ev]
                    good=(j["direction"]==direction and bool(j["vehicle"]) and
                        [e[1] for e in ev]==[s[0] for s in seq] and
                        [e[2] for e in ev]==["2"]+["1"]*(len(seq)-1) and
                        all(t.tzinfo is None and t.date().isoformat()==j["date"] for t in times) and
                        begin<=j["date"]<end and all(a<b for a,b in zip(times,times[1:])) and
                        times[-1]-times[0]<=dt.timedelta(hours=4))
                except (TypeError,ValueError,IndexError,KeyError):good=False
                if not good:
                    counts["invalid_journey"]+=1;continue
                stamps=tuple((t.isoformat(),e[2]) for t,e in zip(times,ev))
                if k in valid and valid[k]!=stamps:
                    banned.add(k)
                valid[k]=stamps
                claims[k].add(did)
            prepared.append((did,lid,display(route_names),o,d,direction,method,seq,valid,route_names,aliases))
    with c:
        for did,lid,label,o,d,direction,method,seq,valid,route_names,aliases in prepared:
            usable={k:v for k,v in valid.items() if k not in banned and len(claims[k])==1}
            if not usable:continue
            c.execute("INSERT INTO directions VALUES(?,?,?,?,?,?,?)",(did,lid,label,o,d,direction,method))
            c.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",[(did,i,*s) for i,s in enumerate(seq,1)])
            c.executemany("INSERT INTO route_labels VALUES(?,?)",[(did,n) for n in sorted(route_names)])
            c.executemany("INSERT INTO stop_labels VALUES(?,?,?)",[(did,i,n) for i,names in enumerate(aliases,1) for n in sorted(names)])
            counts["route_label_variants"]+=len(route_names)-1
            counts["station_label_variants"]+=sum(len(names)-1 for names in aliases)
            counts["directions_with_route_label_variants"]+=int(len(route_names)>1)
            counts["directions_with_station_label_variants"]+=int(any(len(names)>1 for names in aliases))
            counts["directions"]+=1
            counts["stops"]+=len(seq)
            for k,ev in usable.items():
                jid=stable_id(did,k)
                c.execute("INSERT INTO journeys VALUES(?,?,?,?)",(jid,did,ev[0][0][:10],ev[0][0]))
                c.executemany("INSERT INTO observations VALUES(?,?,?,?)",[(jid,i,*e) for i,e in enumerate(ev,1)])
                counts["journeys"]+=1
                counts["observations"]+=len(ev)
        if not counts["journeys"]:raise ValueError("no usable candidate journeys")
        meta={"status":"candidate_only","coverage":"unverified","publication":"disabled",
              "label_policy":"source_variants_unverified_display","start":begin,"end_exclusive":end,"line_snapshot":base["line_snapshot"],
              "relation_snapshot":base["relation_snapshot"],"counts":dict(counts)}
        c.executemany("INSERT INTO metadata VALUES(?,?)",[(k,json.dumps(v,ensure_ascii=False)) for k,v in meta.items()])
    return meta

def materialize(run_dir,dest):
    run_dir=Path(run_dir).resolve(strict=True);dest=Path(dest).resolve()
    if dest.exists() or run_dir in dest.parents or dest in run_dir.parents:
        raise ValueError("destination must be new and outside analysis run")
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".candidate-",dir=dest.parent);os.close(fd)
    try:
        base=json.loads((run_dir/"analysis.json").read_bytes())
        recovery=json.loads((run_dir/"recovery.json").read_bytes())
        with closing(sqlite3.connect((run_dir/"stage.db").as_uri()+"?mode=ro",uri=True)) as stage, closing(sqlite3.connect(tmp)) as db:
            stage.execute("BEGIN")
            meta=build(db,stage,base,recovery)
            if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("invalid candidate database")
        os.link(tmp,dest)
        return meta
    finally:os.unlink(tmp)

def update(run_dir,root):
    """Build a new immutable candidate DB and replace only the candidate pointer."""
    run_dir=Path(run_dir).resolve(strict=True);root=Path(root).resolve()
    if root==run_dir or root in run_dir.parents or run_dir in root.parents:
        raise ValueError("business and analysis directories must be separate")
    root.mkdir(parents=True,exist_ok=True)
    import uuid
    dest=root/(run_dir.name+"-"+uuid.uuid4().hex+".db")
    meta=materialize(run_dir,dest)
    result=dict(meta,run_id=run_dir.name,database=dest.name)
    atomic_json(root/"latest.json",result)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-dir",type=Path,required=True)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--output",type=Path)
    g.add_argument("--root",type=Path)
    a=p.parse_args()
    print(json.dumps(update(a.run_dir,a.root) if a.root else materialize(a.run_dir,a.output),ensure_ascii=False))

if __name__=="__main__":main()
