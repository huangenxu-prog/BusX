"""Deploy an isolated display filter over the currently running fusion API.
No database writes, no App build. Rollback removes only this deployment.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT=Path("/opt/busx-display-roster")
STATE=ROOT/"roster.json"
SERVICE="busx-fusion-api.service"
DROP=Path("/etc/systemd/system")/(SERVICE+".d")/"99-busx-display-roster.conf"
JOB=Path("/etc/systemd/system/busx-display-roster-refresh.service")
TIMER=Path("/etc/systemd/system/busx-display-roster-refresh.timer")
DB=Path("/opt/busx-fusion/busx_staging.sqlite3")
SRC=Path(__file__).resolve().parent

def run(*args):
    return subprocess.check_output(args,text=True).strip()

def ctl(*args):
    subprocess.run(["systemctl",*args],check=True)

def patch_api(s):
    helper='''
# Independent reversible operating roster; never an official retirement.
from functools import lru_cache
import os

@lru_cache(maxsize=2)
def _roster_ids(path,stamp,size,inode):
    data=json.loads(Path(path).read_text())
    ids=data["hidden"]
    if data["schema"]!=1 or not isinstance(ids,list) or any(
        not isinstance(i,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",i) for i in ids):
        raise ValueError("invalid display roster")
    return frozenset(ids)

def _display_hidden():
    p="/opt/busx-display-roster/roster.json"
    try:
        st=os.stat(p)
        return _roster_ids(p,st.st_mtime_ns,st.st_size,st.st_ino)
    except (OSError,ValueError,TypeError,KeyError):
        return frozenset()

def _display_clause(hidden):
    if not hidden:return ""
    return " AND s.id NOT IN ("+",".join("'"+i+"'" for i in sorted(hidden))+")"

'''
    def replace(old,new):
        nonlocal s
        if s.count(old)!=1:raise ValueError("active API incompatible with roster patch: "+old[:90])
        s=s.replace(old,new,1)
    replace("def dispatch(c,path,q,live_cache=None,arrival_cache=None):",
        helper+"def dispatch(c,path,q,live_cache=None,arrival_cache=None):")
    replace('    # Older databases have no official retirement overlay.',
        '    hidden=_display_hidden()\n    display_clause=_display_clause(hidden)\n    # Older databases have no official retirement overlay.')
    replace('        return " AND s.id NOT IN (SELECT id FROM busx_retired_segments)" if exists else ""',
        '        return (" AND s.id NOT IN (SELECT id FROM busx_retired_segments)" if exists else "")+display_clause')
    replace('        items=rows(c,"""SELECT id,official_id,name,latitude,longitude,status FROM busx_stations\n            WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?""",',
        '        active_station = (" AND EXISTS (SELECT 1 FROM busx_route_stops r JOIN busx_segments s ON s.id=r.segment_id WHERE r.station_id=busx_stations.id"+eligible()+")") if hidden else ""\n        items=rows(c,"""SELECT id,official_id,name,latitude,longitude,status FROM busx_stations\n            WHERE latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?"""+active_station,')
    replace('        return 200,{"line":items[0],"segments":enrich_segments(c,segments)}',
        '        if hidden and not segments:return 404,{"error":"not_found"}\n        return 200,{"line":items[0],"segments":enrich_segments(c,segments)}')
    replace('        archived=c.execute("SELECT 1 FROM busx_segments s WHERE id=?"+eligible(),(sid,)).fetchone() is None',
        '        if sid in hidden:return 404,{"error":"not_found"}\n        archived=c.execute("SELECT 1 FROM busx_segments s WHERE id=?"+eligible(),(sid,)).fetchone() is None')
    compile(s,"busx_api.py","exec")
    return s

def quote(arg):
    if any(x in arg for x in ("\n","\r","\x00")):raise ValueError("invalid unit argument")
    return json.dumps(arg.replace("%","%%").replace("$","$$"),ensure_ascii=False)

def http(path):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open("http://127.0.0.1:8788"+path,timeout=15) as r:return json.load(r)

def verify():
    hidden=set(json.loads(STATE.read_text())["hidden"])
    if not hidden:raise ValueError("empty initial hide set; check report")
    health=http("/v1/health")
    if health.get("status")!="ok":raise ValueError("API health failed")
    ids=set()
    for offset in range(0,20000,100):
        d=http("/v1/lines?include_segments=1&limit=100&offset="+str(offset))
        items=d["items"]
        for line in items:ids.update(str(s["id"]) for s in line["segments"])
        if len(items)<100:break
    else:raise ValueError("pagination did not terminate")
    if ids&hidden:raise ValueError("hidden directions leaked into listing")
    with sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True) as c:
        expected={str(r[0]) for r in c.execute("SELECT s.id FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id")}
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='busx_retired_segments'").fetchone():
            expected-={str(r[0]) for r in c.execute("SELECT id FROM busx_retired_segments")}
    expected-=hidden
    if not ids or ids!=expected:raise ValueError("public listing differs from expected roster: "+str((len(ids),len(expected))))
    print("ROSTER_HTTP_OK visible_directions="+str(len(ids))+" hidden="+str(len(hidden)),flush=True)

def remove_units():
    subprocess.run(["systemctl","disable","--now",TIMER.name],check=False)
    subprocess.run(["systemctl","stop",JOB.name],check=False)
    for p in (DROP,JOB,TIMER):p.unlink(missing_ok=True)
    ctl("daemon-reload")
    ctl("restart",SERVICE)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report",type=Path)
    p.add_argument("--rollback",action="store_true")
    a=p.parse_args()
    if os.geteuid()!=0:p.error("run as root")
    if a.rollback:
        if not DROP.is_file():p.error("no roster deployment")
        remove_units()
        if STATE.exists():STATE.rename(ROOT/("rolled-back-"+str(time.time_ns())+".json"))
        print("ROSTER_ROLLBACK_OK",flush=True)
        return
    if not a.report or not a.report.is_file():p.error("review report required")
    if any(x.exists() for x in (DROP,JOB,TIMER,STATE)):p.error("existing deployment/state; refusing overwrite")
    pid=int(run("systemctl","show",SERVICE,"-p","MainPID","--value"))
    if pid<=0:p.error("fusion service is not running")
    cmd=[x.decode() for x in Path("/proc/"+str(pid)+"/cmdline").read_bytes().split(b"\0") if x]
    matches=[i for i,x in enumerate(cmd) if x.endswith("/busx_api.py")]
    if len(matches)!=1 or "python" not in Path(cmd[0]).name:p.error("unexpected live service command")
    i=matches[0]
    live=Path(cmd[i]).resolve(strict=True)
    def opt(name,default):
        if name in cmd:return cmd[cmd.index(name)+1]
        return default
    if Path(opt("--db",str(DB))).resolve()!=DB.resolve() or opt("--port","8788")!="8788":
        p.error("unexpected live service database/port")
    patched=patch_api(live.read_text())
    release=ROOT/("release-"+str(time.time_ns()))
    release.mkdir(parents=True,mode=0o755)
    for file in live.parent.glob("*.py"):
        shutil.copy2(file,release/file.name)
    if (live.parent/"core").is_dir():
        shutil.copytree(live.parent/"core",release/"core",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    (release/"busx_api.py").write_text(patched)
    shutil.copy2(SRC/"operating_roster_policy.py",release/"operating_roster_policy.py")
    cmd[i]=str(release/"busx_api.py")
    changed=False
    try:
        subprocess.run([sys.executable,str(release/"operating_roster_policy.py"),"--self-test"],check=True)
        subprocess.run([sys.executable,str(release/"operating_roster_policy.py"),"--initial",str(a.report)],check=True)
        # Local import/dispatch against the real catalogue; no live upstream call.
        smoke="""import json, busx_api
from contextlib import closing
from pathlib import Path
hidden=set(json.loads(Path('/opt/busx-display-roster/roster.json').read_text())['hidden'])
assert hidden
with closing(busx_api.open_db('/opt/busx-fusion/busx_staging.sqlite3')) as c:
    for sid in list(hidden)[:3]:
        assert busx_api.dispatch(c,'/v1/segments/'+sid,{})[0]==404
    code,d=busx_api.dispatch(c,'/v1/lines',{'include_segments':['1'],'limit':['100']})
    assert code==200 and d['items'] and not any(s['id'] in hidden for l in d['items'] for s in l['segments'])
print('ROSTER_CATALOGUE_SMOKE_OK')
"""
        subprocess.run([sys.executable,"-B","-c",smoke],cwd=release,check=True)
        DROP.parent.mkdir(parents=True,exist_ok=True)
        changed=True
        DROP.write_text("[Service]\nExecStart=\nExecStart="+" ".join(quote(x) for x in cmd)+"\n")
        JOB.write_text("[Unit]\nDescription=BusX display roster refresh\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 "+str(release/"operating_roster_policy.py")+"\n")
        TIMER.write_text("[Unit]\nDescription=Daily reversible BusX operating roster\n[Timer]\nOnCalendar=*-*-* 06:00:00 Asia/Shanghai\nPersistent=true\nUnit="+JOB.name+"\n[Install]\nWantedBy=timers.target\n")
        ctl("daemon-reload")
        ctl("restart",SERVICE)
        for attempt in range(15):
            try:verify();break
            except (OSError,ValueError,KeyError) as exc:
                if attempt==14:raise
                time.sleep(1)
        ctl("enable","--now",TIMER.name)
        print("ROSTER_DEPLOY_OK",flush=True)
    except BaseException:
        if changed:remove_units()
        if STATE.exists():STATE.rename(release/"failed-roster.json")
        print("ROSTER_DEPLOY_FAILED; original service restored if changed",flush=True)
        raise

if __name__=="__main__":main()
