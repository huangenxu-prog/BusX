"""Shared source-detail identity validation."""
import unicodedata

def norm(value):
    return "".join(unicodedata.normalize("NFKC", str(value or "")).split())

def validate(lid, d):
    line=d["line"]
    stations=d["stations"]
    if not isinstance(stations,list) or not 1<=len(stations)<=1000:
        raise ValueError("station count")
    if str(line["lineId"])!=lid:
        raise ValueError("source id mismatch")
    normal=[s for s in stations if str(s["order"])!="999"]
    if not normal or [str(s["order"]) for s in normal]!=[str(i) for i in range(1,len(normal)+1)]:
        raise ValueError("station order")
    if int(line["stationsNum"])!=len(normal):
        raise ValueError("declared station count")
    if norm(normal[0]["sn"])!=norm(line["startSn"]) or norm(normal[-1]["sn"])!=norm(line["endSn"]):
        raise ValueError("endpoint mismatch")
    if any(not s.get("sId") or str(s["sId"]).strip() in ("","0","999") or not norm(s.get("sn")) for s in stations):
        raise ValueError("station identity")
    return {"line":line,"stations":stations,"reverseDirection":d.get("reverseDirection")}
