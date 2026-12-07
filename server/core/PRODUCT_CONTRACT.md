# Supersession note
The 2026-12-07 [backend acceptance policy](BACKEND_ACCEPTANCE.md) supersedes this earlier design's prohibition on storing realtime observations and predictions. This file describes the earlier implementation scope, not current product requirements.

# Product-owned static database
BusX stores only needed business fields: route and direction identities, endpoints, ordered physical platforms with coordinates, verified observed departure samples, and independent first/last service metadata. Acquisition state is recorded per upstream direction ID, including empty and failed responses, without storing live ETA or live vehicle positions. No active network collector is introduced here.
Observed departures are not proof of scheduled first/last service; partial days cannot establish either. GPS observation alone is insufficient for a full timetable.
The product module supplies static detail queries, target registration, observation status and expiry preview. Existing public API and live service remain unchanged. Static API wiring, actual data ingestion, all-direction GPS collection and real-data verification remain pending.
Proposed sample retention: 30 days (minimum 14), configurable. Dry run by default; deletion must be explicitly requested after a backup. Raw production records, old mappings and current static catalogue are not deleted by this module. Static records require validated replacement; disappearance from a snapshot alone does not establish retirement.
