"""Recover missing static catalogue entries on an isolated copy only.
Use exact official identities and existing cross-source governance evidence.
Never infer retirement from missing observations, overwrite existing sequences,
or activate real-time mappings. No network calls.
"""
import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from busx_govern import govern
from busx_detail import norm

sys.path.insert(0,str(Path(__file__).resolve().parent/'core'))
from app_http import read_only
from business_http import latest
from segment_bridge import bridge
from catalogue_merge import protected, match_map

def discover(c):
    local={str(oid) for oid, in c.execute("SELECT official_id FROM busx_segments") if oid}
    groups=defaultdict(list)
    for oid,raw in c.execute("SELECT segment_id,payload FROM official_lines"):
        if oid and str(oid) not in ('0','999') and str(oid) not in local:
            groups[str(oid)].append(raw)
    relations=defaultdict(list)
    for oid,raw in c.execute("SELECT segment_id,payload FROM official_relations"):
        if str(oid) in groups:relations[str(oid)].append(raw)
    result=[]
    for oid,raws in sorted(groups.items()):
        item={'official_segment_id':oid,'segment_id':'2026'+oid,'relation_rows':len(relations[oid])}
        result.append(item)
        def reject(reason):item['decision']=reason
        try:
            rows=[json.loads(raw) for raw in raws]
            if any(str(r.get('id'))!=oid for r in rows):raise ValueError()
            identities={(str(r.get('line_id') or ''),norm(r.get('line_name'))) for r in rows}
            if len(identities)!=1:raise ValueError()
            lid,label=next(iter(identities))
            if not lid or lid in ('0','999') or not label:raise ValueError()
            item.update(official_line_id=lid,name=label)
        except (ValueError,TypeError,AttributeError):
            reject('official_identity_conflict');continue
        parents=c.execute("SELECT id,name FROM busx_lines WHERE official_id=?",(lid,)).fetchall()
        if len(parents)!=1 or parents[0][0]!='2026'+lid or norm(parents[0][1])!=label:
            reject('parent_missing_or_conflict');continue
        parent=parents[0][0]
        if c.execute("SELECT 1 FROM busx_segments WHERE id=?",(item['segment_id'],)).fetchone():
            reject('local_id_collision');continue
        if protected(c,item['segment_id']):
            reject('protected_identity');continue
        if not relations[oid]:
            reject('no_official_relations');continue
        positions=defaultdict(set)
        try:
            for raw in relations[oid]:
                rel=json.loads(raw)
                p=int(str(rel['station_number']))
                st=str(rel.get('station_id') or '')
                name=norm(rel.get('station_name'))
                if not 1<=p<999 or st in ('','0','999') or not name:raise ValueError()
                if rel.get('line_id') is not None and str(rel['line_id'])!=lid:raise ValueError()
                positions[p].add((st,name))
        except (ValueError,KeyError,TypeError,AttributeError):
            reject('invalid_relation');continue
        if len(positions)<2 or set(positions)!=set(range(1,len(positions)+1)):
            reject('incomplete_official_sequence');continue
        if any(len(v)!=1 for v in positions.values()):
            reject('conflicting_official_sequence');continue
        ordered=[next(iter(positions[p])) for p in sorted(positions)]
        if any(c.execute("SELECT id,name FROM busx_stations WHERE official_id=?",(st,)).fetchall()!=[( '2026'+st, name)] and
               [(bid,norm(sn)) for bid,sn in c.execute("SELECT id,name FROM busx_stations WHERE official_id=?",(st,))]!=[('2026'+st,name)]
               for st,name in ordered):
            reject('station_identity_missing_or_conflict');continue
        endpoints=(ordered[0][1],ordered[-1][1])
        target='-'.join(endpoints)
        matches=[r for r in rows if target in (norm(r.get('line_up')),norm(r.get('line_down')))]
        if len(matches)!=len(rows):
            reject('endpoint_conflict');continue
        if any((norm(a),norm(z))==endpoints for a,z in c.execute("SELECT start_name,end_name FROM busx_segments WHERE line_id=?",(parent,))):
            reject('same_direction_exists');continue
        item.update(decision='candidate',parent=parent,endpoints=list(endpoints),stations=['2026'+x[0] for x in ordered],
                    payload=json.dumps(matches[0],ensure_ascii=False,sort_keys=True))
    return result

def apply_preview(c,check=None):
    baseline=govern(c,False)
    confirmed={r['segment_id'] for r in baseline['segments'] if r['decision']=='confirmed'}
    before=check() if check else {}
    missing=discover(c)
    candidates={r['segment_id']:r for r in missing if r['decision']=='candidate'}
    # Trial rows are inserted only in the disposable copy, so competing claims
    # are visible to the existing cross-source governance engine.
    with c:
        for r in candidates.values():
            c.execute("""INSERT INTO busx_segments(id,official_id,line_id,start_name,end_name,status,payload)
                VALUES(?,?,?,?,?,'static_candidate',?)""",(r['segment_id'],r['official_segment_id'],r['parent'],*r['endpoints'],r['payload']))
    trial=govern(c,False)
    by_id={r['segment_id']:r for r in trial['segments']}
    changes=[]
    with c:
        for sid,r in candidates.items():
            ev=by_id[sid]
            if ev['decision']=='recover' and len(ev.get('source_ids',[]))==1 and ev.get('stations')==r['stations'] and ev.get('endpoints')==r['endpoints']:
                r['decision']='dual_source_recovery_candidate'
            else:
                r['decision']='dual_source_review'
                r['reasons']=ev.get('reasons',[])
                c.execute("DELETE FROM busx_segments WHERE id=?",(sid,))
    trial=govern(c,False)
    with c:
        for ev in trial['segments']:
            sid=ev['segment_id']
            if ev['decision']!='recover' or len(ev.get('source_ids',[]))!=1 or protected(c,sid):continue
            if c.execute("SELECT 1 FROM busx_route_stops WHERE segment_id=?",(sid,)).fetchone():continue
            seq=ev.get('stations',[])
            if len(seq)<2:continue
            c.execute("UPDATE busx_segments SET start_name=?,end_name=? WHERE id=?",(*ev['endpoints'],sid))
            c.executemany("""INSERT INTO busx_route_stops(segment_id,position,station_id,source,source_order,status)
                VALUES(?,?,?,'official',?,'static_candidate')""",((sid,p,st,str(p)) for p,st in enumerate(seq,1)))
            changes.append({'segment_id':sid,'action':'insert_segment' if sid in candidates else 'fill_sequence',
                            'stations':len(seq),'source_id':ev['source_ids'][0]})
        # A trial candidate without a complete sequence may not survive.
        for sid,r in candidates.items():
            if r['decision']=='dual_source_recovery_candidate' and not c.execute("SELECT 1 FROM busx_route_stops WHERE segment_id=?",(sid,)).fetchone():
                c.execute("DELETE FROM busx_segments WHERE id=?",(sid,))
                r['decision']='protected_or_competing'
    after=govern(c,False)
    now={r['segment_id'] for r in after['segments'] if r['decision']=='confirmed'}
    if not confirmed<=now or any(r['segment_id'] not in now for r in changes):
        raise ValueError('existing or new dual-source confirmation regression')
    if check:
        new=check()
        if any(new.get(k)!=v for k,v in before.items()):raise ValueError('historical mapping regression')
    else:new={}
    if [tuple(r) for r in c.execute('PRAGMA integrity_check')]!=[('ok',)] or c.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('database integrity failure')
    changed={r['segment_id'] for r in changes}
    for item in missing:
        item.pop('payload',None)
        if item['segment_id'] in changed:item['decision']='recovered_on_copy'
    unresolved=[{'segment_id':r['segment_id'],'name':r.get('name'),'decision':r['decision'],'reasons':r.get('reasons',[]),
                 'details_considered':len(r.get('details_considered',[]))}
                for r in after['segments'] if r['decision']!='confirmed']
    return {'status':'isolated_preview_only','before':baseline['counts'],'after':after['counts'],
            'historical_mappings_before':len(before),'historical_mappings_after':len(new),
            'missing_counts':dict(Counter(r['decision'] for r in missing)),
            'unresolved_reasons':dict(Counter(x for r in unresolved for x in r['reasons'])),
            'unresolved_details':unresolved,'missing':missing,'changes':changes,
            'added_stops':sum(r['stations'] for r in changes)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('legacy','business','analysis','output'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args()
    live=a.legacy.resolve(strict=True)
    out=a.output.resolve()
    if out.exists() or out.parent==live.parent:p.error('new isolated output directory required')
    business,pointer=latest(a.business)
    stage=(a.analysis/pointer['run_id']/'stage.db').resolve(strict=True)
    out.mkdir(mode=0o700)
    try:
        with closing(read_only(live)) as l, closing(read_only(business)) as c, closing(read_only(stage)) as s, closing(sqlite3.connect(out/'catalogue.sqlite3')) as d:
            l.backup(d)
            d.execute('PRAGMA foreign_keys=ON')
            c.execute('BEGIN');s.execute('BEGIN')
            report=apply_preview(d,lambda:match_map(bridge(c,d,s)))
        report['run_id']=pointer['run_id']
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        summary={k:v for k,v in report.items() if k not in ('missing','changes','unresolved_details')}
        summary['changes']=dict(Counter(r['action'] for r in report['changes']))
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        print('CATALOGUE_PREVIEW_OK',out)
    except BaseException:
        # Never leave a failed trial copy looking deployable.
        (out/'FAILED').touch()
        raise
if __name__=='__main__':main()
