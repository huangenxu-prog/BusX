"""Produce a publication document only from explicitly reviewed analysis evidence.

The mapping and analysis reports are immutable inputs. Review selection must
pin both reports by SHA256 and explicitly select each observed journey.
"""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from analyze import atomic_json

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def prepare(mapping_raw,analysis_raw,review):
    if review.get("mapping_sha256")!=digest(mapping_raw) or review.get("analysis_sha256")!=digest(analysis_raw):
        raise ValueError("reviewed evidence changed")
    if not review.get("revision") or not review.get("reviewer"):
        raise ValueError("review provenance required")
    mapping=json.loads(mapping_raw)
    analysis=json.loads(analysis_raw)
    if analysis.get("status")!="candidate_only":
        raise ValueError("unexpected analysis report")
    m={}
    for row in mapping["directions"]:
        sid=row["source_id"]
        if sid in m:raise ValueError("duplicate source mapping")
        m[sid]=row
    a={}
    for row in analysis["directions"]:
        key=(row["official_id"],row["origin"],row["destination"])
        if key in a:raise ValueError("duplicate analysis direction")
        a[key]=row
    used=set()
    output=[]
    for selected in review["directions"]:
        sid=selected["source_id"]
        if sid in used:raise ValueError("duplicate review direction")
        used.add(sid)
        mr=m[sid]
        if mr["status"]!="unique_candidate" or len(mr["candidates"])!=1:
            raise ValueError("unresolved mapping")
        if mr["official_snapshot"]!=analysis["line_snapshot"]:
            raise ValueError("official snapshot mismatch")
        option=mr["candidates"][0]
        ar=a[(option["official_id"],option["origin"],option["destination"])]
        if ar["status"]!="candidate":
            raise ValueError("unresolved journey evidence")
        if not selected.get("reason"):
            raise ValueError("review reason required")
        indexes=selected["journey_indexes"]
        if not indexes or any(type(i) is not int or i<0 or i>=len(ar["journeys"]) for i in indexes) or len(set(indexes))!=len(indexes):
            raise ValueError("invalid journey selection")
        samples=defaultdict(set)
        for i in indexes:
            j=ar["journeys"][i]
            if j["status"]!="candidate":raise ValueError("unexpected journey status")
            samples[j["date"]].add(j["departure"])
        output.append({"source_id":sid,"name":mr["name"],"origin":mr["origin"],"destination":mr["destination"],
            "evidence":{"status":"approved","reference":review["revision"],"reviewer":review["reviewer"],
                "reason":selected["reason"],"mapping_sha256":review["mapping_sha256"],
                "analysis_sha256":review["analysis_sha256"],"official_id":option["official_id"],
                "journey_indexes":indexes},
            "samples":[{"date":day,"departures":sorted(times)} for day,times in sorted(samples.items())]})
    if not output:raise ValueError("empty review")
    return {"schema":1,"revision":review["revision"],"directions":output}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("mapping","analysis","review","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.resolve() in [p.resolve() for p in (a.mapping,a.analysis,a.review)]:
        p.error("output must not overwrite evidence")
    doc=prepare(a.mapping.read_bytes(),a.analysis.read_bytes(),json.loads(a.review.read_text()))
    atomic_json(a.output,doc)
    print(json.dumps({"approved_directions":len(doc["directions"])}))
if __name__=="__main__":main()
