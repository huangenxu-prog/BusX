# Recent observed departure reference

Supersedes the planned timetable integration. Do not bulk download FCSK history. Official static line/station relations and actual arrival/departure events are the intended historical/base data sources; Chelaile remains the live vehicle and ETA source. Existing Chelaile static paths remain in use until official direction/segment mappings pass coverage and consistency checks. Do not change the homepage.

GET /transit/v1/departure-references/{chelaile_direction_id}?date=YYYY-MM-DD

Return 404 when evidence is inadequate or mapping is ambiguous. JSON fields: line_id, name, origin, destination, service_date (requested Shanghai local day), day_type (weekday/weekend of actual sample, calendar classification only), sample_dates (distinct prior local days in last 14 days, at least one, same sample day type), departures (unique HH:mm), source ("shaoxing_observed_departures"). The client rejects legacy planned schedules, stale/incorrect dates and mismatched identities. Display as 近期发车时间参考, not a schedule; show sample count and latest sample date.

Server publication may use a partial single-day observed window, explicitly identified as historical reference; it must require station IDs mapped per route variant, corroborated actual starting departures (not intermediate visits), and separately identified short turns. Do not stitch trajectories solely by masked plate. Publish observed times from the latest matching calendar day, or latest other day explicitly labeled if unavailable; do not fabricate missing departures. Special-day patterns not yet supported; omit when uncertain. One sample day is sufficient for initial publication, not proof of a planned timetable. Preserve raw evidence independently; never delete historic routes based only on absent events. Eight complete days with no evidence for regular urban routes may flag review, not confirm retirement.

Build 24 requests the feed by default; unavailable records return 404 and the existing placeholder remains. No credentials in the client. Existing realtime endpoint unchanged. No actual data is provided by this contract.
