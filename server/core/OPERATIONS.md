# Daily analysis and operational boundaries

The timer is a deployment template only; it has not been installed or enabled.
It runs analysis at 03:30 China time, using the previous 7 calendar days and excluding the current day. Each run has a unique directory. Failures leave latest.json unchanged. Reports remain candidates, not published timetables. Source collection must be independently verified and scheduled before this timer; it is not implemented by daily.py. In particular, actual government pagination, incremental semantics, credentials and retention require inspection of the production collector. Do not infer complete collection from event bounds.

Run the pilot first. Do not install or enable the timer until real data analysis has been reviewed. No changes to nginx, live queries, existing services or iOS. Run directories accumulate; retention and storage sizing must be assessed using actual production data. Automatic deletion is deliberately not enabled.

The experimental collect_events.py collector is isolated from production. Its database must be outside the raw source directory. It saves per-page progress with event inserts, verifies head and boundary fingerprints, and resumes or restarts safely on detected drift. Stable observed pages do not establish complete historical coverage; late corrections or changes within unobserved pages can be missed. A separate historical reconciliation pass, data integration and verified retention cleanup are still required. Do not run alongside the current backfill, and do not enable timers until real data testing is complete.
