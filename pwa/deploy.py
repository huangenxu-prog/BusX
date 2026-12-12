#!/usr/bin/env python3
"""Deploy only BusX PWA static files and the existing 8443 Caddy site.
No Xray/Hysteria, firewall, certificate, or 443 changes.
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

DOMAIN="m.artfish.top"
ROOT=Path("/var/www/busx-pwa")
CFG=Path("/etc/caddy/Caddyfile")
SNIPPET=Path("/etc/caddy/busx-pwa.caddy")
CURRENT=ROOT/"current"
JOURNAL=ROOT/"last-deploy.json"
ASSETS=("index.html","app.css","app.js","api.js","sw.js","manifest.webmanifest","hills.svg","icon.png")
SRC=Path(__file__).resolve().parent
CHELAILE_CHECK="/transit/v1/stops/nearby?city_id=044&lat=29.99&lng=120.58&limit=1"

def run(*args):
    return subprocess.check_output(args,text=True).strip()
def atomic(path,data,mode=0o644):
    fd,tmp=tempfile.mkstemp(prefix="."+path.name+".",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode);os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def symlink(path,target):
    if not target:
        path.unlink(missing_ok=True);return
    tmp=path.with_name("."+path.name+".new")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target);os.replace(tmp,path)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
def upstream_url(value):
    u=urllib.parse.urlsplit(value)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.path not in ("","/") or u.query or u.fragment or not re.fullmatch(r"[A-Za-z0-9.-]+",u.hostname):
        raise ValueError("upstream must be a verified HTTPS origin, no path")
    if u.port not in (None,443,8443):raise ValueError("unexpected upstream port")
    if u.hostname==DOMAIN:raise ValueError("upstream loop")
    return "https://"+u.netloc,u.netloc
def upstream_check(base):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def get(path):
        with opener.open(base+"/busx/v1/"+path,timeout=20) as r:
            if r.geturl()!=base+"/busx/v1/"+path:raise ValueError("unexpected upstream redirect")
            return json.load(r)
    with opener.open(base+CHELAILE_CHECK,timeout=10) as r:
        if r.geturl()!=base+CHELAILE_CHECK or not isinstance(json.load(r).get("stops"),list):
            raise ValueError("Chelaile upstream contract not available")
    health=get("health")
    if health.get("status")!="ok":raise ValueError("upstream health failed")
    lines=get("lines?limit=1&include_segments=1")
    if not lines.get("items") or not lines["items"][0].get("segments"):raise ValueError("upstream catalogue empty")
    return lines["items"][0]["segments"][0]["id"]
def site_patch(raw):
    # Only replace the exact known placeholder in the explicit 8443 site.
    text=raw.decode()
    start=list(re.finditer(r"(?m)^\s*(?:https://)?m\.artfish\.top:8443\s*\{[^\S\n]*$",text))
    if len(start)!=1:raise ValueError("Expected unique m.artfish.top:8443 Caddy site; original configuration untouched")
    begin=start[0].end()
    end=re.search(r"(?m)^\}",text[begin:])
    if not end:raise ValueError("Expected unindented site closing brace")
    end=begin+end.start()
    block=text[begin:end]
    directive="import "+str(SNIPPET)
    if re.search(r"(?m)^\s*"+re.escape(directive)+r"\s*$",block):return raw
    pat=r'(?m)^([ \t]*)respond[ \t]+"BusX PWA Server OK"(?:[ \t]+200)?[ \t]*$'
    if len(re.findall(pat,block))!=1:raise ValueError("Expected exact BusX PWA Server OK placeholder; original configuration untouched")
    block=re.sub(pat,lambda m:m[1]+directive,block)
    return (text[:begin]+block+text[end:]).encode()
def snippet(base,host):
    return ("""# BusX PWA only; imported inside m.artfish.top:8443
@busx_api {
    method GET
    path /busx/v1/health /busx/v1/lines /busx/v1/lines/* /busx/v1/stations /busx/v1/stations/* /busx/v1/stops/nearby /busx/v1/segments/* /busx/v1/app/arrivals/batch
}
handle @busx_api {
    reverse_proxy """+base+""" {
        header_up Host """+host+"""
        header_down Cache-Control "no-store"
        transport http {
            dial_timeout 10s
            response_header_timeout 25s
        }
    }
}
@chelaile_api {
    method GET
    path /transit/v1/stops/nearby /transit/v1/stops/detail /transit/v1/lines/detail /transit/v1/lines/refresh
}
handle @chelaile_api {
    reverse_proxy """+base+""" {
        header_up Host """+host+"""
        header_down Cache-Control "no-store"
        transport http {
            dial_timeout 6s
            response_header_timeout 7s
        }
    }
}
handle /transit/* {
    respond 404
}
handle /busx/* {
    respond 404
}
handle {
    root * /var/www/busx-pwa/current
    header Cache-Control "no-cache"
    header X-Content-Type-Options "nosniff"
    header Referrer-Policy "no-referrer"
    header Permissions-Policy "geolocation=(self)"
    header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    file_server
}
""").encode()
def validate():
    subprocess.run(["caddy","validate","--config",str(CFG),"--adapter","caddyfile"],check=True)
def reload():
    subprocess.run(["systemctl","reload","caddy"],check=True)
def local(path):
    return run("curl","--noproxy","*","--silent","--show-error","--fail","--max-time","25",
               "--resolve",DOMAIN+":8443:127.0.0.1","https://"+DOMAIN+":8443"+path)
def smoke():
    if "我爱绍兴" not in local("/"):raise ValueError("PWA index failed")
    manifest=json.loads(local("/manifest.webmanifest"))
    if manifest.get("display")!="standalone":raise ValueError("manifest failed")
    if "network-only" not in local("/sw.js"):raise ValueError("worker failed")
    h=json.loads(local("/busx/v1/health"))
    if h.get("status")!="ok":raise ValueError("API health failed")
    lines=json.loads(local("/busx/v1/lines?limit=1&include_segments=1"))
    if not lines.get("items"):raise ValueError("API catalogue empty")
    if not isinstance(json.loads(local(CHELAILE_CHECK)).get("stops"),list):raise ValueError("Chelaile proxy smoke failed")
    print("PWA_HTTPS_API_SMOKE_OK",flush=True)
def restore(j):
    backup=Path(j["backup"])
    atomic(CFG,(backup/"Caddyfile").read_bytes(),j["config_mode"])
    if j["old_snippet"]:atomic(SNIPPET,(backup/"snippet").read_bytes())
    else:SNIPPET.unlink(missing_ok=True)
    symlink(CURRENT,j["old_current"])
    validate();reload()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream",default="https://8.153.96.190")
    p.add_argument("--rollback",action="store_true")
    p.add_argument("--check-only",action="store_true")
    a=p.parse_args()
    if os.geteuid()!=0:p.error("run as root")
    if not CFG.is_file() or CFG.is_symlink():p.error("expected regular /etc/caddy/Caddyfile")
    if run("systemctl","is-active","caddy")!="active":p.error("Caddy not active")
    ROOT.mkdir(mode=0o755,parents=True,exist_ok=True)
    if ROOT.is_symlink() or CURRENT.exists() and not CURRENT.is_symlink():p.error("unexpected release directory")
    with (ROOT/".deploy.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.rollback:
            if not JOURNAL.is_file():p.error("no deployment to roll back")
            j=json.loads(JOURNAL.read_text())
            if sha(CFG)!=j["new_config_sha"] or sha(SNIPPET)!=j["new_snippet_sha"] or not CURRENT.is_symlink() or os.readlink(CURRENT)!=j["new_current"]:
                p.error("configuration changed since deploy; refusing to overwrite")
            restore(j)
            previous=Path(j["backup"])/"previous-journal.json"
            if previous.exists():atomic(JOURNAL,previous.read_bytes(),0o600)
            else:JOURNAL.unlink()
            print("PWA_ROLLBACK_OK");return
        base,host=upstream_url(a.upstream)
        candidate=site_patch(CFG.read_bytes())
        # Confirm real backend TLS and catalogue before touching running config.
        sid=upstream_check(base);print("PWA_UPSTREAM_OK",sid,flush=True)
        for name in ASSETS:
            if not (SRC/name).is_file():raise ValueError("missing asset "+name)
        expected=run("git","-C",str(SRC),"hash-object","icon.png")
        if expected!="e76261df352162187c03d3ed47c93412d3ae657a":raise ValueError("approved icon mismatch")
        if a.check_only:
            print("PWA_PREFLIGHT_OK");return
        revision=run("git","-C",str(SRC),"rev-parse","HEAD")
        if run("git","-C",str(SRC),"status","--porcelain","--","."):raise ValueError("PWA checkout modified; refusing untracked deployment")
        stamp=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        release=ROOT/"releases"/(revision[:12]+"-"+stamp);release.mkdir(parents=True,mode=0o755)
        for name in ASSETS:
            shutil.copyfile(SRC/name,release/name);(release/name).chmod(0o644)
        backup=ROOT/"backups"/stamp;backup.mkdir(parents=True,mode=0o700)
        if JOURNAL.exists():shutil.copyfile(JOURNAL,backup/"previous-journal.json")
        shutil.copyfile(CFG,backup/"Caddyfile")
        if SNIPPET.exists():shutil.copyfile(SNIPPET,backup/"snippet")
        j={"backup":str(backup),"config_mode":CFG.stat().st_mode&0o777,"old_snippet":SNIPPET.exists(),
           "old_current":os.readlink(CURRENT) if CURRENT.is_symlink() else None,"new_current":str(release),"revision":revision}
        try:
            atomic(SNIPPET,snippet(base,host))
            atomic(CFG,candidate,j["config_mode"])
            symlink(CURRENT,str(release))
            validate();reload();smoke()
            j.update(new_config_sha=sha(CFG),new_snippet_sha=sha(SNIPPET))
            atomic(JOURNAL,json.dumps(j,indent=2).encode(),0o600)
        except BaseException:
            restore(j)
            print("PWA_DEPLOY_FAILED_ROLLED_BACK",file=sys.stderr,flush=True)
            raise
        print("PWA_DEPLOY_OK",revision,"https://"+DOMAIN+":8443",flush=True)
if __name__=="__main__":main()
