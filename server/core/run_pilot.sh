#!/usr/bin/env bash
# Offline only: no production service or raw database writes.
set -euo pipefail
if [[ $# != 4 ]]; then
  echo "Usage: $0 SOURCE_DIR NEW_RUN_DIR START_DATE END_EXCLUSIVE" >&2; exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
source_dir="$(realpath "$1")"
run="$(realpath -m "$2")"
[[ "$run" != "$source_dir" && "$run" != "$source_dir/"* ]] || { echo "Run must be outside raw data directory" >&2; exit 2; }
mkdir "$run"
python3 -m unittest discover -s "$here" -v
python3 "$here/ingest.py" --db "$run/stage.db" --kind lines --input "$source_dir/lines_clean.json" > "$run/lines.json"
python3 "$here/ingest.py" --db "$run/stage.db" --kind relations --input "$source_dir/relations_clean.json" > "$run/relations.json"
python3 "$here/analyze.py" --stage "$run/stage.db" --events "$source_dir/city_events.db" --start "$3" --end "$4" --output "$run/analysis.json" | tee "$run/summary.json"
python3 "$here/backup.py" "$run/stage.db" "$run/stage-backup.db"
echo "PILOT_OK $run"
