# Historical official origin plans (optional)
Deploy the audited origin index with --origin-index on the existing app_http service.
Only scope=origin_day can use it; no ETA, no live approvals, no station writes.
Recheck unique official segment and complete ordered physical station IDs for
each served reference. A prior single day within seven days is selected;
prefer matching weekday/weekend class, then recency. For the installed legacy
client, age 0 and 1 are deliberately excluded because the client labels
yesterday as observed data. Never use expired schedules. Unmatched targets
use the existing observed-reference path. Index is loaded on startup; regenerate
and restart with an explicitly selected new audited index. Source_date is
the real source day; source_semantics is historical_planned_departure_not_observed.
The legacy screen may still say "yesterday" in its heading; the date note
shows the actual older day and says it is an estimate. No client change here.
