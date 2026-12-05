# Independent official departure schedule contract

Status: client decoder/rendering implemented; disabled until real data validated. No production deployment, no requests to government interfaces, no changes to existing Chelaile or MusicX services.

## Source inspection before collection

On the existing authorized server, inspect only the schema and a small sample of the FCSK response. Do not print appsecret, signature or credentials. The existing /opt/busx-data/sync.py is not modified. Confirm the interface identifier, pagination, validity and service-day fields from actual response. Do not assume every dated record represents a current timetable.

## Matching

Use actual Chelaile direction ID as lookup key; candidate official record must have exact route name, ordered origin/destination, and applicable service date. If multiple candidates disagree, omit the schedule. Never infer departure times from first/last or fill missing trips. Preserve raw source record and approval evidence separately. Do not use old fusion tables as an authority for direction mapping.

## HTTP contract (not deployed)

GET /transit/v1/official-schedules/{chelaile_direction_id}?date=YYYY-MM-DD

Return 404 for unmatched/unapproved/no applicable schedule. Return JSON with line_id, name, origin, destination, valid_from, valid_through, service_date, departures (array of HH:mm strings), source ("shaoxing_official"). Date fields use Shanghai local dates. This is a proposed internal contract, not a claim about official API field names. Only expose approved data and ensure rights to redistribution. Do not use upstream credentials in the client.

## Activation

After real official data extraction, audit sample 511 directions against public posted schedules, confirm matches, deploy an independent read-only endpoint without changing existing routes, and enable BusXOfficialScheduleEnabled in the app Info.plist. Until then the page clearly states that no verified complete timetable is available.
