"""Conservative station sequence extraction from official snapshot evidence."""
from collections import defaultdict
from reconcile import norm

def paths(c,official_id,origin,destination):
    active=c.execute("SELECT digest FROM active_snapshots WHERE kind='relations'").fetchone()
    if not active:return []
    groups=defaultdict(lambda:defaultdict(set))
    for seg,pos,sid,label,pid in c.execute("""SELECT segment_id,position,event_station_id,label,physical_source_id
        FROM station_observations WHERE digest=? AND official_id=?""",(active[0],official_id)):
        if not seg or not sid or not label:continue
        try:n=int(pos)
        except ValueError:continue
        if n<1:continue
        groups[seg][n].add((sid,label,pid))
    results=[]
    for seg,g in groups.items():
        if len(g)<2 or sorted(g)!=list(range(1,len(g)+1)) or any(len(v)!=1 for v in g.values()):continue
        stops=[next(iter(g[n])) for n in sorted(g)]
        if norm(stops[0][1])!=norm(origin) or norm(stops[-1][1])!=norm(destination):continue
        results.append({"segment_id":seg,"snapshot":active[0],"stops":[
            {"position":n,"event_station_id":sid,"label":label,"physical_source_id":pid}
            for n,(sid,label,pid) in enumerate(stops,1)]})
    return sorted(results,key=lambda r:r["segment_id"])

def bind_platform(c,source,source_id,platform_id,evidence):
    import json
    if not all(isinstance(x,str) and x.strip() for x in (source,source_id,platform_id)):
        raise ValueError("missing physical identity")
    if not evidence or evidence.get("status")!="approved" or not evidence.get("reference"):
        raise ValueError("physical identity approval required")
    old=c.execute("SELECT platform_id FROM platform_sources WHERE source=? AND source_id=?",(source,source_id)).fetchone()
    if old and old[0]!=platform_id:raise ValueError("physical identity conflict")
    c.execute("INSERT OR IGNORE INTO platform_sources VALUES(?,?,?,?)",
        (source,source_id,platform_id,json.dumps(evidence,ensure_ascii=False,sort_keys=True)))
