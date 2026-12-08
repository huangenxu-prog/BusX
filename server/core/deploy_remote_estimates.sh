#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID == 0 ]] || { echo "Run as root"; exit 1; }
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
[[ $(git -C "$repo" branch --show-current) == rebuild/clean-architecture ]]
[[ -z $(git -C "$repo" status --porcelain --untracked-files=no) ]]
sha=$(git -C "$repo" rev-parse HEAD)
rel=/opt/busx-core/releases/remote-estimates-${sha:0:12}
state=/opt/busx-remote-estimates
snapshot=/opt/busx-official-plans/remote_estimates.json
api=busx-remote-estimate-api.service
job=busx-remote-estimate-daily.service
timer=busx-remote-estimate-daily.timer
units=/etc/systemd/system
conf=$(readlink -e /etc/nginx/sites-enabled/busx-ip)
[[ -f "$conf" ]]
for name in "$api" "$job" "$timer"; do
    [[ ! -e "$units/$name" && $(systemctl show "$name" -p LoadState --value) == not-found ]] || { echo "Existing $name; refusing overwrite"; exit 1; }
done
[[ -z $(ss -H -ltn 'sport = :18767') ]] || { echo "Port 18767 occupied"; exit 1; }
mkdir -p "$state"
exec 9>"$state/deploy.lock"
flock -n 9
log="$state/deploy-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$log") 2>&1
echo "Deployment log: $log"
if [[ ! -d "$rel" ]]; then
    mkdir "$rel"
    git -C "$repo" archive "$sha" server | tar -x -C "$rel"
fi
cd "$rel/server/core"
python3 -m unittest test_remote_estimates -v
common=(--business /opt/busx-core-business --analysis /opt/busx-core-analysis --legacy /opt/busx-fusion/busx_staging.sqlite3)
if ! python3 - "$snapshot" <<'PY'
import datetime as d,json,sys
from zoneinfo import ZoneInfo
try:
    x=json.load(open(sys.argv[1]))
    assert x["schema"]==1 and x["service_date"]==d.datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    assert x["is_realtime"] is False and x["source"]=="matched_historical_observations" and x["items"]
except (OSError,ValueError,KeyError,AssertionError):
    sys.exit(1)
PY
then
    python3 remote_estimates.py "${common[@]}" --output "$snapshot"
fi
nginx -t
backup=$(mktemp -d "$state/deploy.XXXXXXXX")
cp -a "$conf" "$backup/nginx.before"
printf '%s\n' "$conf" > "$backup/nginx.path"
printf '%s\n' "$sha" > "$backup/revision"
changed=0
rollback() {
    local rc=$1 line=$2 command=$3
    trap - ERR
    set +e
    echo "Deployment failed: exit=$rc line=$line command=$command"
    echo "Removing only newly added estimate services."
    journalctl -u "$api" -n 20 --no-pager
    for f in "$backup"/proxy-*.headers "$backup"/proxy-*.stderr; do
        [[ ! -f "$f" ]] || { echo "===== $f ====="; cat "$f"; }
    done
    systemctl disable --now "$timer"
    systemctl stop "$api" "$job"
    rm -f "$units/$api" "$units/$job" "$units/$timer"
    systemctl daemon-reload
    if [[ $changed == 1 ]]; then
        cp -a "$backup/nginx.before" "$conf"
        nginx -t && systemctl reload nginx
    fi
    echo "Backup: $backup"
    exit 1
}
trap 'rollback "$?" "$LINENO" "$BASH_COMMAND"' ERR
cat > "$units/$api" <<EOF
[Unit]
Description=BusX independent historical estimate API
After=network.target
[Service]
Type=simple
WorkingDirectory=$rel/server/core
ExecStart=/usr/bin/python3 -u $rel/server/core/app_http.py --business /opt/busx-core-business --analysis /opt/busx-core-analysis --legacy /opt/busx-fusion/busx_staging.sqlite3 --port 18767 --estimate-file $snapshot
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
[Install]
WantedBy=multi-user.target
EOF
cat > "$units/$job" <<EOF
[Unit]
Description=BusX daily historical estimate snapshot
After=busx-core-analysis.service busx-governance.service
[Service]
Type=oneshot
WorkingDirectory=$rel/server/core
ExecStart=/usr/bin/python3 -u $rel/server/core/remote_estimates.py --business /opt/busx-core-business --analysis /opt/busx-core-analysis --legacy /opt/busx-fusion/busx_staging.sqlite3 --output $snapshot
UMask=0077
TimeoutStartSec=1800
EOF
cat > "$units/$timer" <<EOF
[Unit]
Description=Daily BusX remote estimate snapshot
[Timer]
OnCalendar=*-*-* 05:15:00 Asia/Shanghai
Persistent=true
Unit=$job
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemd-analyze verify "$units/$api" "$units/$job" "$units/$timer"
systemctl start "$api"
curl --noproxy "*" -fsS --retry 10 --retry-connrefused --retry-delay 1 --max-time 15 http://127.0.0.1:18767/v1/app/estimates/daily > "$backup/local.json"
cmp "$snapshot" "$backup/local.json"
changed=1
python3 - "$conf" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
marker="    location = /busx/v1/app/arrivals/batch {"
assert s.count(marker)==1,"Existing route marker not unique"
assert "/busx/v1/app/estimate-coverage" not in s and "/busx/v1/app/estimates/daily" not in s
new=""
for route in ("estimate-coverage","estimates/daily"):
    new+=f"    location = /busx/v1/app/{route} {{\n        proxy_pass http://127.0.0.1:18767/v1/app/{route};\n    }}\n"
p.write_text(s.replace(marker,new+marker))
PY
nginx -t
systemctl reload nginx
# Test the actual IP virtual host without environment proxies or external routing.
# Allow old nginx workers to drain after graceful reload. Keep HTTP error evidence.
probe() {
    local route=$1 output=$2 tag=$3 code attempt
    for attempt in {1..8}; do
        code=$(curl --noproxy '*' --connect-to 8.153.96.190:443:127.0.0.1:443 \
            -ksS --connect-timeout 4 --max-time 15 \
            -D "$backup/proxy-$tag.headers" -o "$output" -w '%{http_code}' \
            "https://8.153.96.190/busx/v1/app/$route" 2>"$backup/proxy-$tag.stderr") || true
        echo "HTTPS $route attempt=$attempt status=${code:-transport_error}"
        if [[ "$code" == 200 ]]; then return 0; fi
        cat "$backup/proxy-$tag.stderr"
        sleep 1
    done
    return 1
}
probe estimates/daily "$backup/proxied.json" daily
cmp "$snapshot" "$backup/proxied.json"
probe estimate-coverage "$backup/coverage.json" coverage
cat "$backup/coverage.json"
echo
systemctl enable "$api"
systemctl enable --now "$timer"
systemctl is-active "$api"
systemctl list-timers --all "$timer" --no-pager
trap - ERR
echo "REMOTE_ESTIMATE_DEPLOY_OK $sha"
echo "Nginx backup: $backup/nginx.before"
