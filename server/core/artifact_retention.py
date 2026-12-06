"""Preview/prune expired managed analysis runs and immutable business snapshots.

Keep the active pointers and the immediately previous business snapshot.
Only recognized, complete managed outputs qualify; no legacy or pilot paths.
"""
import argparse
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
from event_store import window

RUN=re.compile(r"(\d{4}-\d{2}-\d{2})-[0-9a-f]{32}")
DB=re.compile(r"(\d{4}-\d{2}-\d{2}-[0-9a-f]{32})-[0-9a-f]{32}\.db")
FILES={"stage.db","stage.db-wal","stage.db-shm","analysis.json","recovery.json","summary.json"}

def read(path):
    if path.is_symlink() or not path.is_file():raise ValueError("invalid pointer")
    return json.loads(path.read_text())

def expired(run,cutoff):
    m=RUN.fullmatch(run)
    if not m:return False
    # Run date is the exclusive end of the seven-day analysis window.
    return dt.date.fromisoformat(m[1])-dt.timedelta(days=1)<cutoff

def cleanup(analysis,business,as_of,apply=False):
    analysis=Path(analysis).resolve(strict=True);business=Path(business).resolve(strict=True)
    if analysis==business or analysis in business.parents or business in analysis.parents:
        raise ValueError("separate roots required")
    cutoff=dt.date.fromisoformat(window(as_of)[0])
    pointer=read(business/"latest.json")
    latest=read(analysis/"latest.json")
    maintenance=read(analysis/"maintenance_latest.json")
    current=pointer["database"]
    m=DB.fullmatch(current)
    if not m or m[1]!=pointer["run_id"] or not (business/current).is_file() or (business/current).is_symlink():
        raise ValueError("invalid current business snapshot")
    protected_runs={pointer["run_id"],latest["run_id"],maintenance["analysis"]["run_id"]}
    protected_db={current}
    prior=maintenance.get("business")
    if prior:
        name=prior["database"]
        match=DB.fullmatch(name)
        if not match or match[1]!=prior["run_id"]:raise ValueError("invalid maintenance pointer")
        protected_db.add(name);protected_runs.add(prior["run_id"])
    if not all(RUN.fullmatch(x) for x in protected_runs):raise ValueError("invalid protected run")
    candidates=[p for p in business.iterdir() if p.is_file() and not p.is_symlink() and DB.fullmatch(p.name)]
    older=sorted((p for p in candidates if p.name!=current),key=lambda p:(p.stat().st_mtime_ns,p.name),reverse=True)
    if older:
        protected_db.add(older[0].name);protected_runs.add(DB.fullmatch(older[0].name)[1])
    dbs=[p for p in candidates if p.name not in protected_db and expired(DB.fullmatch(p.name)[1],cutoff)]
    runs=[]
    for p in analysis.iterdir():
        if p.is_symlink() or not p.is_dir() or p.name in protected_runs or not expired(p.name,cutoff):continue
        children=list(p.iterdir())
        if any(x.is_symlink() or not x.is_file() or x.name not in FILES for x in children):continue
        if not {"stage.db","analysis.json","summary.json"}.issubset({x.name for x in children}):continue
        if read(p/"summary.json").get("run_id")!=p.name:continue
        runs.append((p,children))
    result={"cutoff_exclusive":cutoff.isoformat(),"business_files":[p.name for p in dbs],
            "analysis_runs":[p.name for p,_ in runs],"protected_business":sorted(protected_db),
            "protected_runs":sorted(protected_runs),"applied":apply}
    if apply:
        # Caller is the single managed analysis service after successful refresh.
        # Refuse to prune if another writer switched a pointer since planning.
        if read(business/"latest.json")!=pointer or read(analysis/"latest.json")!=latest or read(analysis/"maintenance_latest.json")!=maintenance:
            raise RuntimeError("snapshot pointers changed")
        for p in dbs:p.unlink()
        for p,children in runs:
            for child in children:child.unlink()
            p.rmdir()
    return result

def managed(analysis,business,as_of,apply=False):
    if apply and (Path(analysis).resolve()!=Path("/opt/busx-core-analysis") or Path(business).resolve()!=Path("/opt/busx-core-business")):
        raise ValueError("apply allowed only for managed roots")
    return cleanup(analysis,business,as_of,apply)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--analysis",type=Path,required=True)
    p.add_argument("--business",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    today=dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    print(json.dumps(managed(a.analysis,a.business,today,a.apply),ensure_ascii=False))
if __name__=="__main__":main()
