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

def select_identity(oid, rows, relations):
    """Select a relation-owned identity only for explicitly linked variants.
    This is evidence for static recovery, not a current-service declaration.
    """
    if any(str(r.get('id'))!=oid for r in rows):raise ValueError('official_identity_conflict')
    identities={(str(r.get('line_id') or ''),norm(r.get('line_name'))) for r in rows}
    if any(lid in ('','0','999') or not name for lid,name in identities):
        raise ValueError('official_identity_conflict')
    if len(identities)==1:
        lid,name=next(iter(identities))
        return lid,name,rows,'single_identity'
    parsed=[json.loads(raw) for raw in relations]
    owners={str(rel.get('line_id') or '') for rel in parsed}
    if len(owners)!=1 or '' in owners:
        raise ValueError('relation_owner_ambiguous')
    lid=next(iter(owners))
    selected=[r for r in rows if str(r['line_id'])==lid]
    names={norm(r['line_name']) for r in selected}
    if not selected or len(names)!=1:raise ValueError('relation_owner_ambiguous')
    if any(str(r.get('p_route_id') or '')!=lid for r in rows if str(r['line_id'])!=lid):
        raise ValueError('unlinked_identity_conflict')
    # Every variant must describe the same endpoint pair; different branches
    # sharing a segment ID must remain in review.
    pairs={(norm(r.get('line_up')),norm(r.get('line_down'))) for r in rows}
    if len({tuple(sorted(x)) for x in pairs})!=1:
        raise ValueError('alias_endpoint_conflict')
    return lid,next(iter(names)),selected,'explicit_parent_relation_owner'

def discover(c):
    local={str(oid) for oid, in c.execute("SELECT official_id FROM busx_segments") if oid}
    groups=defaultdict(list)
    parent_names=defaultdict(set)
    for oid,raw in c.execute("SELECT segment_id,payload FROM official_lines"):
        try:
            row=json.loads(raw)
            parent_names[str(row.get('line_id') or '')].add(norm(row.get('line_name')))
        except (ValueError,TypeError,AttributeError):pass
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
            lid,label,selected,method=select_identity(oid,rows,relations[oid])
            item.update(official_line_id=lid,name=label,identity_method=method,
                        related_identities=sorted({str(r['line_id']) for r in rows}))
        except (ValueError,TypeError,AttributeError,KeyError) as exc:
            reason=str(exc)
            reject(reason if reason in ('relation_owner_ambiguous','unlinked_identity_conflict','alias_endpoint_conflict') else 'official_identity_conflict');continue
        parents=c.execute("SELECT id,name FROM busx_lines WHERE official_id=?",(lid,)).fetchall()
        parent='2026'+lid
        if parents and (len(parents)!=1 or parents[0][0]!=parent or norm(parents[0][1])!=label):
            reject('parent_missing_or_conflict');continue
        if not parents:
            if parent_names[lid]!={label} or c.execute("SELECT 1 FROM busx_lines WHERE id=?",(parent,)).fetchone():
                reject('parent_missing_or_conflict');continue
            item['new_parent']=True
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
                if (item.get('new_parent') or rel.get('line_id') is not None) and str(rel.get('line_id') or '')!=lid:raise ValueError()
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
        matches=[r for r in selected if target in (norm(r.get('line_up')),norm(r.get('line_down')))]
        if len(matches)!=len(selected):
            reject('endpoint_conflict');continue
        if any((norm(a),norm(z))==endpoints for a,z in c.execute("SELECT start_name,end_name FROM busx_segments WHERE line_id=?",(parent,))):
            reject('same_direction_exists');continue
        item.update(decision='candidate',parent=parent,endpoints=list(endpoints),stations=['2026'+x[0] for x in ordered],
                    payload=json.dumps(matches[0],ensure_ascii=False,sort_keys=True))
    return result

def insert_parent(c,r):
    cols={x[1]:x for x in c.execute("PRAGMA table_info(busx_lines)")}
    values={'id':r['parent'],'official_id':r['official_line_id'],'name':r['name']}
    if 'status' in cols:values['status']='static_candidate'
    if 'payload' in cols:values['payload']=r['payload']
    if any(col[3] and col[4] is None and name not in values for name,col in cols.items()):
        raise ValueError('unsupported parent schema: required columns')
    keys=list(values)
    c.execute("INSERT INTO busx_lines ("+','.join(keys)+") VALUES ("+','.join('?' for _ in keys)+")",
              [values[k] for k in keys])

def apply_preview(c,check=None):
    baseline=govern(c,False)
    confirmed={r['segment_id'] for r in baseline['segments'] if r['decision']=='confirmed'}
    before=check() if check else {}
    missing=discover(c)
    candidates={r['segment_id']:r for r in missing if r['decision']=='candidate'}
    # Trial rows are inserted only in the disposable copy, so competing claims
    # are visible to the existing cross-source governance engine.
    new_parents=set()
    with c:
        for r in candidates.values():
            if r.get('new_parent') and r['parent'] not in new_parents:
                insert_parent(c,r)
                new_parents.add(r['parent'])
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
    with c:
        for parent in new_parents:
            c.execute("""DELETE FROM busx_lines WHERE id=? AND NOT EXISTS
                         (SELECT 1 FROM busx_segments WHERE line_id=?)""",(parent,parent))
    added_parents=sorted(p for p in new_parents if c.execute("SELECT 1 FROM busx_lines WHERE id=?",(p,)).fetchone())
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
            'identity_methods':dict(Counter(r.get('identity_method','unresolved') for r in missing)),
            'added_parent_count':len(added_parents),'added_parents':added_parents,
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
