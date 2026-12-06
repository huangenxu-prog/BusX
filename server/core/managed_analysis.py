"""Daily candidate analysis of the managed event store; no publication/deletion."""
import argparse
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from daily import run
from maintenance_pilot import retention_preview
from analyze import atomic_json
from business_snapshot import update

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--business-root",type=Path,help="optional isolated candidate catalogue directory")
    a=p.parse_args()
    today=dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    summary=run(a.source,a.root,today+dt.timedelta(days=1),7,a.db,True)
    result={"status":"candidate_only","analysis":summary,
            "current_day":today.isoformat(),"current_day_complete":False,
            "retention":retention_preview(a.db,today),"publication":"disabled"}
    if a.business_root:
        result["business"]=update(a.root/summary["run_id"],a.business_root)
    atomic_json(a.root/"maintenance_latest.json",result)
    print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":
    main()
