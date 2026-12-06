# BusX independent data core — phase 1
Isolated from the legacy fusion and live adapter. No production deployment.
The canonical database owns UUID route/direction/platform IDs; opaque upstream IDs are unique only in their source namespace. Names are attributes. Physical platform identity must be explicitly mapped, not inferred from equal names.
Published departure samples are separate from candidates and raw events. Only evidence-approved samples may enter publication. This module does not yet import or approve production candidates. The previous 840 candidate intervals are not verified timetables.
Run: python3 -m unittest discover -s server/core -v
Next: import official snapshots and existing trusted mappings, reconcile journey evidence, transactional publication and read-only compatibility HTTP adapter. Keep /v1/departure-references response contract. No changes to real-time endpoints, polling, UI or feature scope. Never replace the production database during pilot work.
