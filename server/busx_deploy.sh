#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
base=/opt/busx-fusion
db=$base/busx_staging.sqlite3
managed=$base/managed
unit=busx-fusion-api.service
unitpath=/etc/systemd/system/$unit
src=$(cd "$(dirname "$0")" && pwd)
action=${1:-deploy}
[[ $EUID == 0 && -f $db && ! -L $managed ]]
mkdir -p "$managed/releases" "$managed/runs"
exec 9>>"$base/.busx-maintenance.lock"
flock -n 9 || { echo "BusX maintenance already running" >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
link_release() {
    ln -s "$1" "$run/new-current"
    mv -Tf "$run/new-current" "$managed/current"
}
restore_run() {
    if systemctl is-active --quiet "$unit"; then systemctl stop "$unit" || return 1; fi
    python3 "$src/busx_backup.py" --restore "$run/database.sqlite3" "$db" || return 1
    if [[ -s $run/previous ]]; then
        link_release "$(cat "$run/previous")" || return 1
        install -m644 "$managed/current/$unit" "$unitpath" || return 1
    else
        rm -f "$managed/current" "$unitpath"
    fi
    systemctl daemon-reload || return 1
    if [[ -e $run/was-active ]]; then systemctl start "$unit" || return 1; fi
    if [[ -e $run/was-enabled ]]; then systemctl enable "$unit" || return 1; fi
}
if [[ $action == rollback ]]; then
    run=$(readlink -e "$managed/last-deploy")
    [[ -f $run/database.sqlite3 && ! -e $run/rolled-back ]]
    python3 "$src/busx_backup.py" "$db" "$run/before-rollback-$(date +%s%N).sqlite3"
    systemctl disable "$unit"
    restore_run
    touch "$run/rolled-back"
    echo "ROLLBACK_OK $run"
    exit
fi
[[ $action == deploy ]]
revision=$(git -C "$src" rev-parse HEAD)
[[ $(git -C "$src" branch --show-current) == integration/shaoxing-data ]]
[[ -z $(git -C "$src" status --porcelain -- .) ]]
release=$managed/releases/$revision
# Refuse to adopt another unit or an independently started listener.
fragment=$(systemctl show -p FragmentPath --value "$unit" || true)
if [[ -e $unitpath || -n $fragment ]]; then
    [[ $fragment == "$unitpath" && -e $managed/current/$unit ]]
    cmp -s "$unitpath" "$managed/current/$unit"
    [[ -z $(systemctl show -p DropInPaths --value "$unit") ]]
fi
if ! systemctl is-active --quiet "$unit"; then
    [[ -z $(ss -H -ltn 'sport = :8788') ]] || { echo "8788 already occupied" >&2; exit 1; }
fi
run=$(mktemp -d "$managed/runs/run.XXXXXXXX")
if [[ ! -d $release ]]; then
    mkdir "$run/code"
    git -C "$src/.." archive "$revision" server | tar -x -C "$run/code"
    mv "$run/code/server" "$release"
fi
python3 "$release/busx_preflight.py" --db "$db" >"$run/before.json"
python3 "$release/busx_govern.py" --db "$db" >"$run/preview.json"
readlink "$managed/current" >"$run/previous" || true
if systemctl is-active --quiet "$unit"; then touch "$run/was-active"; fi
if systemctl is-enabled --quiet "$unit"; then touch "$run/was-enabled"; fi
python3 "$release/busx_backup.py" "$db" "$run/database.sqlite3"
on_error() {
    trap - ERR
    echo "Deployment failed; recovering BusX. Log directory $run" >&2
    if [[ -e $unitpath ]]; then systemctl disable "$unit" || true; fi
    restore_run || { echo "Recovery incomplete: $run" >&2; exit 2; }
    exit 1
}
trap on_error ERR
if [[ -e $run/was-active ]]; then systemctl stop "$unit"; fi
python3 "$release/busx_govern.py" --db "$db" --apply >"$run/governance.json"
python3 "$release/busx_preflight.py" --db "$db" >"$run/after.json"
link_release "$release"
install -m644 "$release/$unit" "$unitpath"
systemctl daemon-reload
systemctl enable --now "$unit"
python3 "$release/busx_accept.py" >"$run/http.json"
ln -s "$run" "$run/deployed"
mv -Tf "$run/deployed" "$managed/last-deploy"
trap - ERR
echo "DEPLOY_OK $revision $run"
