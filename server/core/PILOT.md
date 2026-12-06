# Offline production-data pilot (no deployment)
Use a new directory. Do not replace existing databases or services. Commands from repository root:
```sh
mkdir -p /opt/busx-core-pilot
python3 server/core/ingest.py --db /opt/busx-core-pilot/stage.db --kind lines --input /opt/busx-data/lines_clean.json
python3 server/core/ingest.py --db /opt/busx-core-pilot/stage.db --kind relations --input /opt/busx-data/relations_clean.json
python3 server/core/analyze.py --stage /opt/busx-core-pilot/stage.db --events /opt/busx-data/city_events.db --start 2026-12-04 --end 2026-12-05 --output /opt/busx-core-pilot/analysis.json
```
The event database is opened read-only. The date range is inclusive start, exclusive end. Actual event bounds are reported; a partial day must not be interpreted as full service coverage. The event type/direction assumptions remain to be verified with actual data. Strict complete paths are intentionally conservative; compare missing-path and incomplete-journey counts against previous candidates before relaxing rules. Masked vehicle IDs cannot prove a trip. No candidate is automatically published. The pilot does not call the live API. Real-data performance and schema compatibility have not yet been verified.
