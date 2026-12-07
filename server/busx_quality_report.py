"""Read-only quality audit; known catalogue is NOT a certified active roster.
No network requests, no writes to source databases, no guessed identities.
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from busx_govern import govern

sys.path.insert(0,str(Path(__file__).resolve().parent/'core'))
from app_http import Catalogue
from business_query import metadata
from yesterday_reference import reference

def readonly(path):
    c=sqlite3.connect(Path(path).resolve(strict=True).as_uri()+'?mode=ro',uri=True,timeout=5)
    c.execute('PRAGMA query_only=ON')
    return c

def has(c,table):
    return bool(c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(table,)).fetchone())

def metric(n,d):
    return {'numerator':n,'denominator':d,'percent':round(100*n/d,2) if d else None}

def catalogue_audit(c,governed):
    # These are saved official catalogue identities, not a certified complete active roster.
    segments=list(c.execute("""SELECT s.id,s.official_id,l.id,l.official_id,l.name
        FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id ORDER BY s.id"""))
    retired={r[0] for r in c.execute('SELECT id FROM busx_retired_segments')} if has(c,'busx_retired_segments') else set()
    current=[r for r in segments if r[0] not in retired]
    retired_official={str(r[1]) for r in segments if r[0] in retired and r[1]}
    official={str(r[0]) for r in c.execute('SELECT DISTINCT segment_id FROM official_lines') if r[0] and str(r[0]) not in ('0','999')}
    source_active=official-retired_official
    by_official=defaultdict(list)
    for r in current:
        if r[1]:by_official[str(r[1])].append(r[0])
    missing=sorted(source_active-set(by_official))
    duplicates={k:v for k,v in by_official.items() if len(v)>1}
    known=source_active|set(by_official)
    unknown_local=[r[0] for r in current if not r[1]]
    denominator=len(known)+len(unknown_local)
    reports={r['segment_id']:r for r in governed['segments']}
    stops=defaultdict(list)
    for sid,p,st,official_id in c.execute("""SELECT r.segment_id,r.position,r.station_id,s.official_id
      FROM busx_route_stops r LEFT JOIN busx_stations s ON s.id=r.station_id
      ORDER BY r.segment_id,r.position"""):
        stops[sid].append((p,st,official_id))
    items=[]
    for sid,oid,lid,line_oid,name in current:
        ev=reports.get(sid,{})
        seq=stops[sid]
        complete=len(seq)>=2 and [x[0] for x in seq]==list(range(1,len(seq)+1)) and all(x[1] and x[2] for x in seq)
        decision=ev.get('decision','not_reviewed')
        identity_unique=bool(oid and str(oid) in source_active and len(by_official[str(oid)])==1)
        confirmed=complete and identity_unique and decision=='confirmed'
        items.append({'segment_id':sid,'official_id':oid,'line_id':lid,'official_line_id':line_oid,
                      'name':name,'stop_count':len(seq),'structurally_complete':bool(complete),
                      'confirmed':bool(confirmed),'decision':decision,'reasons':ev.get('reasons',[]),
                      'chelaile_source_ids':ev.get('source_ids',[])})
    line_groups=defaultdict(list)
    for row in items:line_groups[row['line_id']].append(row)
    return {'denominator_scope':'saved official segment IDs plus current local extras; active roster completeness unverified',
            'final_acceptance':False,'known_direction_count':denominator,'current_local_directions':len(current),
            'known_local_lines':len(line_groups),'local_lines_all_directions_confirmed':sum(all(x['confirmed'] for x in rows) for rows in line_groups.values()),
            'official_segment_ids':len(source_active),'retired_local_segments':len(retired),
            'official_segment_presence':metric(sum(len(by_official[k])==1 for k in source_active),len(source_active)),
            'structurally_complete_local_directions':metric(sum(r['structurally_complete'] for r in items),len(current)),
            'confirmed_complete_directions':metric(sum(r['confirmed'] for r in items),denominator),
            'dual_source_confirmed_directions':metric(sum(r['confirmed'] and len(r['chelaile_source_ids'])==1 for r in items),denominator),
            'local_stop_occurrences':sum(r['stop_count'] for r in items),
            'missing_official_segment_ids':missing,'duplicate_official_segment_ids':duplicates,
            'local_without_official_catalogue':[r[0] for r in current if not r[1] or str(r[1]) not in source_active],
            'decision_counts':dict(Counter(r['decision'] for r in items)),'directions':items}

def history_audit(business,analysis,legacy,static,day):
    path,run,index,counts,matched_stops=Catalogue(business,analysis,legacy).snapshot()
    current={r['segment_id']:r for r in static['directions']}
    denom=static['known_direction_count']
    origins=[];stops=0;covered=0;matched=0;sample_count=0
    with closing(readonly(path)) as c:
        c.execute('BEGIN')
        for sid,(did,positions) in index.items():
            if sid not in current:continue
            matched+=1
            for pos in sorted(positions):
                result=reference(c,did,pos,day)
                samples=result['samples']
                stops+=1;covered+=bool(samples);sample_count+=len(samples)
                if pos==1:
                    clocks=[s['reference_at'][11:19] for s in samples]
                    origins.append({'segment_id':sid,'samples':len(clocks),'first_observed':min(clocks,default=None),
                                    'last_observed':max(clocks,default=None),'distinct_hours':len({x[:2] for x in clocks})})
        meta=metadata(c)
    available=sum(x['samples']>0 for x in origins)
    return {'run_id':run,'snapshot_start':meta['start'],'snapshot_end_exclusive':meta['end_exclusive'],
            'service_date':day,'source_date':(dt.date.fromisoformat(day)-dt.timedelta(days=1)).isoformat(),
            'matched_directions':matched,'matched_stop_occurrences':stops,'sample_count':sample_count,
            'origin_any_reference':metric(available,denom),
            'origin_without_reference':[r['segment_id'] for r in static['directions'] if r['segment_id'] not in {x['segment_id'] for x in origins if x['samples']}],
            'origin_usable_timetable_coverage':None,
            'origin_note':'Any observation is not proof of a usable full-day timetable; missing time bands require review.',
            'stop_reference_within_matched':metric(covered,stops),
            'stop_reference_vs_known_local_occurrences':metric(covered,static['local_stop_occurrences']),
            'origins':origins}

def archive_audit(path):
    if not Path(path).is_file():return {'status':'not_present'}
    with closing(readonly(path)) as c:
        c.execute('BEGIN')
        return {'status':'present','kinds':[dict(zip(('kind','snapshots','source_directions','oldest_epoch','latest_epoch'),r))
                for r in c.execute('SELECT kind,COUNT(*),COUNT(DISTINCT source_line),MIN(observed_epoch),MAX(observed_epoch) FROM upstream_snapshots GROUP BY kind')]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('legacy','business','analysis','archive','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--date',type=dt.date.fromisoformat)
    a=p.parse_args()
    day=(a.date or dt.datetime.now(ZoneInfo('Asia/Shanghai')).date()).isoformat()
    # Both governance and history use read-only snapshots; independent snapshots may change between reads.
    with closing(readonly(a.legacy)) as c:
        governed=govern(c,False)
        c.execute('BEGIN')
        static=catalogue_audit(c,governed)
    report={'generated_at':dt.datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),'catalogue':static,
            'realtime_coverage':None,'realtime_note':'Not measured; no extra live requests are made.'}
    try:report['history']=history_audit(a.business,a.analysis,a.legacy,static,day)
    except (OSError,ValueError,KeyError,sqlite3.Error,RuntimeError) as e:report['history']={'status':'unavailable','error':str(e)}
    try:report['archive']=archive_audit(a.archive)
    except (OSError,sqlite3.Error) as e:report['archive']={'status':'unavailable','error':str(e)}
    with a.output.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    summary=dict(report,catalogue={k:v for k,v in static.items() if k not in ('directions','missing_official_segment_ids','duplicate_official_segment_ids','local_without_official_catalogue')})
    if 'origins' in summary['history']:summary['history']={k:v for k,v in summary['history'].items() if k not in ('origins','origin_without_reference')}
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    print('REPORT',a.output)
if __name__=='__main__':main()
