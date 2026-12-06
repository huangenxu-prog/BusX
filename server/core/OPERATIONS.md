# Daily analysis and operational boundaries

The timer is a deployment template only; it has not been installed or enabled.
It runs analysis at 03:30 China time, using the previous 14 calendar days and excluding the current day. Each run has a unique directory. Failures leave latest.json unchanged. Reports remain candidates, not published timetables. Source collection must be independently verified and scheduled before this timer; it is not implemented by daily.py. In particular, actual government pagination, incremental semantics, credentials and retention require inspection of the production collector. Do not infer complete collection from event bounds.

Run the pilot first. Do not install or enable the timer until real data analysis has been reviewed. No changes to nginx, live queries, existing services or iOS. Run directories accumulate; retention and storage sizing must be assessed using actual production data. Automatic deletion is deliberately not enabled.
