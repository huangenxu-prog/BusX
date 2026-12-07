# BusX App data contract
The client renders the public API. Collection and snapshot implementation are not client dependencies.
- Static search, nearby stations and route identities: existing /v1/lines, /v1/stations, /v1/stops/nearby, /v1/segments/{id}, /v1/stations/{id}/routes.
- Stop arrivals: GET /v1/app/arrivals/batch?target=segment_id,position,station_id (repeat up to ten targets). Ordered row per target. Identity mismatch is an error, not no data.
- reference_mode is server selected: realtime (valid arrivals), historical_candidate (historical_reference.reference_epochs, absolute seconds, not vehicles), pending (refresh_pending), unavailable (not_verified, unavailable, empty, no_prediction). target_changed and unknown statuses are errors. Transport failure remains an error; do not switch endpoints.
- Origin day: same path with scope=origin_day, position=1 only. status, date, source_date, departure_clocks (sorted HH:mm, China time), reference_epochs and legacy samples. Empty means no reference, not a planned timetable.
- Vehicle positions: existing /v1/segments/{id}/live; no historical substitute.
- Keep existing UI labels and layout. Local clock formatting, countdown and expiry are presentation functions. No raw event selection or date reconstruction in the app.
- Legacy response fields remain for Build 30. Deploy API before new client installation.
- Offline fixtures exercise live, historical, unavailable, pending, invalid target and HTTP failure independently of collection.

- Fault isolation: historical failure does not block startup or valid live predictions. When live transport fails, only an exact matched historical reference is eligible. If neither source can serve a result, return reference_mode=error, status=source_error, never silently no data. history_status and live_source_status distinguish source errors from normal responses. Invalid/mismatched upstream identity remains a request failure.
- Origin request errors and normal no_reference are distinct. Vehicle status is distinct from empty positions. Refresh historical origin reference periodically, reject prior service day. Cache arrival identity by segment, station and position.
- Legacy direct adapters are retained solely for compatibility and isolated regression fixtures; production calls the combined arrival contract. Release gate checks new fields against deployed service before packaging.

- The combined contract is the default for refresh; direct live-only calls require explicit opt-in for compatibility tests. live_source_status records request success/failure, not proof of realtime coverage. All unknown/changed target modes are explicit errors. Release gate checks types, state consistency and empty responses, not just HTTP 200.

- Build 32 presentation correction: projected historical arrival epochs are rendered as approximate remaining minutes, never red/live. Full-day origin departure clocks remain unchanged. Expired reference times disappear; countdown uses absolute epochs without reconstructing a date or selecting raw events.

- Optional server-side multi-day reference (`--multi-day`): select a single prior observed day within the snapshot and seven-day lookback; same weekday/weekend class first, recent day for arrivals, wider observed hour coverage for origin. No union of different days, no fabricated trip, source_date remains the actual observation date. Ordinary yesterday-only audits retain their original meaning.
