"""Scheduled offline preview and bounded transactional empty-sequence recovery.
Never creates a live parent/direction, changes populated sequences or grants
live approval. A full preview checks competing claims; replay verifies the
selected subset independently against a fresh snapshot.
"""
import argparse
import datetime as dt
import json
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from busx_catalogue_preview import apply_preview,read_only,latest,bridge,match_map,govern,protected
from busx_catalogue_apply import replay,integrity
from busx_maintenance import writer_lock

def eligible(c,row):
    if row['action']!='fill_sequence':return False
    sid=row['segment_id']
    ident=c.execute("""SELECT s.official_id,l.official_id FROM busx_segments s
        JOIN busx_lines l ON l.id=s.line_id WHERE s.id=?""",(sid,)).fetchone()
    if not ident:return False
    oid,lid=ident
    # Require all explicit relation ownership fields to agree with the
    # existing parent. Missing ownership remains manual review.
    owners=set()
    for raw, in c.execute("SELECT payload FROM official_relations WHERE segment_id=?",(oid,)):
        try:owners.add(str(json.loads(raw).get('line_id') or ''))
        except (TypeError,ValueError,AttributeError):return False
    return owners=={str(lid)} and bool(lid)

def conflict_candidates(c,preview):
    """A failed full preview is never deployable; extract only existing,
    independently evidenced empty-sequence candidates for checked replay."""
    rows=[]
    for ev in govern(c,False)['segments']:
        sid=ev['segment_id']
        if ev['decision']!='recover' or len(ev.get('source_ids',[]))!=1 or protected(c,sid):
            continue
        if c.execute('SELECT 1 FROM busx_route_stops WHERE segment_id=?',(sid,)).fetchone():
            continue
        stations=ev.get('stations',[])
        seq=preview.execute('SELECT position,station_id FROM busx_route_stops WHERE segment_id=? ORDER BY position',(sid,)).fetchall()
        ends=preview.execute('SELECT start_name,end_name FROM busx_segments WHERE id=?',(sid,)).fetchone()
        if len(stations)<2 or seq!=list(enumerate(stations,1)) or ends!=tuple(ev.get('endpoints',[])):
            continue
        rows.append(dict(segment_id=sid,action='fill_sequence',stations=len(stations),source_id=ev['source_ids'][0]))
    return rows

def safe_subset(c,preview,report,rows,check):
    """Bisect only known evidence conflicts, on a disposable shadow.
    Every successful batch preserves all previous confirmations and mappings.
    Unexpected errors fail closed; the final live replay checks again."""
    accepted=[]
    skipped=[]
    with closing(sqlite3.connect(':memory:')) as shadow:
        c.backup(shadow)
        shadow.execute('PRAGMA foreign_keys=ON')
        def attempt(batch):
            if not batch:return
            try:
                replay(shadow,preview,dict(report,changes=batch),check)
            except ValueError as exc:
                reason=str(exc)
                if reason not in ('historical mapping regression','dual-source regression') and not reason.startswith('reviewed evidence changed: '):
                    raise
                if len(batch)==1:
                    skipped.append(dict(segment_id=batch[0]['segment_id'],reason=reason))
                    return
                mid=len(batch)//2
                attempt(batch[:mid])
                attempt(batch[mid:])
            else:
                accepted.extend(batch)
        attempt(rows)
    return accepted,skipped

def cycle(c,folder,check,limit=50,preview_fn=apply_preview):
    if not 1<=limit<=50:raise ValueError('cycle limit')
    folder=Path(folder)
    with closing(sqlite3.connect(':memory:')) as preview:
        c.backup(preview)
        preview.execute('PRAGMA foreign_keys=ON')
        full_conflict=False
        try:
            report=preview_fn(preview,lambda:check(preview))
        except ValueError as exc:
            if str(exc)!='historical mapping regression':raise
            full_conflict=True
            report={'status':'conflicted_preview_only','changes':conflict_candidates(c,preview)}
        eligible_rows=[r for r in report['changes'] if eligible(c,r)]
        # The replay envelope authorizes only checked existing empty sequences;
        # the original conflicted report remains explicitly non-deployable.
        replay_report=dict(report,status='isolated_preview_only')
        selected,skipped=safe_subset(c,preview,replay_report,eligible_rows[:limit],check)
        report['full_preview_mapping_conflict']=full_conflict
        report['conflicts']=skipped
        report['accepted_segments']=[r['segment_id'] for r in selected]
        (folder/'preview.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        out={'status':'no_safe_changes' if skipped else 'no_eligible_changes',
             'preview_changes':len(report['changes']),'full_preview_mapping_conflict':full_conflict,
             'eligible_selected':len(selected),'conflict_skipped':len(skipped),
             'deferred':len(report['changes'])-len(selected)}
        if selected:
            path=folder/'before.sqlite3'
            # Allow ample space for backup plus SQLite temporary/journal files.
            pages=c.execute('PRAGMA page_count').fetchone()[0]
            size=pages*c.execute('PRAGMA page_size').fetchone()[0]
            if shutil.disk_usage(folder).free<max(256*1024**2,3*size):
                raise ValueError('insufficient disk space for backup')
            with path.open('xb'):pass
            with closing(sqlite3.connect(path)) as backup:
                c.backup(backup);integrity(backup)
            print('BACKUP_OK',path,flush=True)
            out.update(replay(c,preview,dict(replay_report,changes=selected),check))
        return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('legacy','business','analysis','output-root'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--limit',type=int,default=50)
    a=p.parse_args()
    if not 1<=a.limit<=50:p.error('limit 1..50')
    live=a.legacy.resolve(strict=True)
    root=a.output_root.resolve()
    if root==live.parent:p.error('isolated output root required')
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    with writer_lock(live):
        folder=Path(tempfile.mkdtemp(prefix=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d-%H%M%S-'),dir=root))
        try:
            business,pointer=latest(a.business)
            stage=(a.analysis/pointer['run_id']/'stage.db').resolve(strict=True)
            with closing(sqlite3.connect(live.as_uri()+'?mode=rw',uri=True,timeout=10)) as c,closing(read_only(business)) as hist,closing(read_only(stage)) as st:
                c.execute('PRAGMA foreign_keys=ON')
                hist.execute('BEGIN');st.execute('BEGIN')
                result=cycle(c,folder,lambda db:match_map(bridge(hist,db,st)),a.limit)
            result['run_id']=pointer['run_id']
            (folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
            print(json.dumps(result,ensure_ascii=False,indent=2))
            print('CATALOGUE_CYCLE_OK',folder,flush=True)
        except BaseException:
            (folder/'FAILED').touch()
            raise
if __name__=='__main__':main()
