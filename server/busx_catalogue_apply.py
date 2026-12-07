"""Replay only reviewed empty-sequence repairs against a fresh live snapshot.
No whole-database replacement, new segments, approvals, or upstream requests.
"""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from busx_catalogue_preview import govern,protected,read_only,latest,bridge,match_map
from busx_maintenance import writer_lock

def changes_from_report(report):
    if report.get('status')!='isolated_preview_only':raise ValueError('invalid preview')
    rows=report['changes']
    if not rows or any(r['action']!='fill_sequence' for r in rows):
        raise ValueError('only existing empty sequences supported')
    ids=[r['segment_id'] for r in rows]
    if len(ids)!=len(set(ids)):raise ValueError('duplicate segment')
    return rows

def replay(c,preview,report,check=None):
    rows=changes_from_report(report)
    version=c.execute('PRAGMA data_version').fetchone()[0]
    with closing(sqlite3.connect(':memory:')) as trial:
        c.backup(trial)
        trial.execute('PRAGMA foreign_keys=ON')
        baseline=govern(trial)
        evidence={r['segment_id']:r for r in baseline['segments']}
        old=check(trial) if check else {}
        inserts=[]
        with trial:
            for r in rows:
                sid=r['segment_id']
                ev=evidence.get(sid,{})
                seq=list(map(tuple,preview.execute('SELECT position,station_id FROM busx_route_stops WHERE segment_id=? ORDER BY position',(sid,))))
                ends=preview.execute('SELECT start_name,end_name FROM busx_segments WHERE id=?',(sid,)).fetchone()
                if (ev.get('decision')!='recover' or protected(trial,sid) or
                    ev.get('source_ids')!=[r['source_id']] or
                    seq!=list(enumerate(ev.get('stations',[]),1)) or len(seq)!=r['stations'] or
                    not ends or tuple(ends)!=tuple(ev.get('endpoints',[]))):
                    raise ValueError('reviewed evidence changed: '+sid)
                if trial.execute('SELECT 1 FROM busx_route_stops WHERE segment_id=?',(sid,)).fetchone():
                    raise ValueError('sequence no longer empty: '+sid)
                inserts.append((sid,tuple(ends),seq))
                fill(trial,sid,tuple(ends),seq)
        after=govern(trial)
        confirmed={r['segment_id'] for r in after['segments'] if r['decision']=='confirmed'}
        prior={r['segment_id'] for r in baseline['segments'] if r['decision']=='confirmed'}
        if not prior|{r['segment_id'] for r in rows} <= confirmed:
            raise ValueError('dual-source regression')
        new=check(trial) if check else {}
        if any(new.get(k)!=v for k,v in old.items()):raise ValueError('historical mapping regression')
        integrity(trial)
        with c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('PRAGMA data_version').fetchone()[0]!=version:
                raise ValueError('live catalogue changed; rerun against fresh snapshot')
            for sid,ends,seq in inserts:fill(c,sid,ends,seq)
            integrity(c)
    return {'status':'applied','changes':len(inserts),'added_stops':sum(len(x[2]) for x in inserts),
            'before':baseline['counts'],'after':after['counts'],
            'historical_mappings_before':len(old),'historical_mappings_after':len(new)}

def fill(c,sid,ends,seq):
    if c.execute('SELECT 1 FROM busx_route_stops WHERE segment_id=?',(sid,)).fetchone():raise ValueError('existing sequence')
    if c.execute('UPDATE busx_segments SET start_name=?,end_name=? WHERE id=?',(*ends,sid)).rowcount!=1:raise ValueError('missing segment')
    c.executemany("""INSERT INTO busx_route_stops(segment_id,position,station_id,source,source_order,status)
        VALUES(?,?,?,'official',?,'static_candidate')""",((sid,p,st,str(p)) for p,st in seq))

def integrity(c):
    if [tuple(r) for r in c.execute('PRAGMA integrity_check')]!=[('ok',)] or c.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('database integrity failure')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('legacy','preview','business','analysis','backup'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--apply',action='store_true')
    a=p.parse_args()
    if not a.apply:p.error('explicit --apply required')
    live=a.legacy.resolve(strict=True)
    if (a.preview/'FAILED').exists():p.error('failed preview')
    report=json.loads((a.preview/'report.json').read_text())
    changes_from_report(report)
    business,pointer=latest(a.business)
    stage=(a.analysis/pointer['run_id']/'stage.db').resolve(strict=True)
    with writer_lock(live),closing(sqlite3.connect(live.as_uri()+'?mode=rw',uri=True,timeout=10)) as c,closing(read_only(a.preview/'catalogue.sqlite3')) as prev,closing(read_only(business)) as hist,closing(read_only(stage)) as st:
        c.execute('PRAGMA foreign_keys=ON')
        hist.execute('BEGIN');st.execute('BEGIN');prev.execute('BEGIN')
        with a.backup.open('xb'):pass
        with closing(sqlite3.connect(a.backup)) as backup:
            c.backup(backup);integrity(backup)
        print('BACKUP_OK',a.backup,flush=True)
        result=replay(c,prev,report,lambda db:match_map(bridge(hist,db,st)))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        print('CATALOGUE_INCREMENT_OK')
if __name__=='__main__':main()
