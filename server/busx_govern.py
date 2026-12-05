"""Reconcile specific current route snapshots against immutable official evidence."""
from contextlib import nullcontext
from busx_maintenance import writer_lock
import argparse
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from busx_fusion import norm, official_id, route_name
from busx_detail import validate


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def schemas(c):
    c.execute("""CREATE TABLE IF NOT EXISTS busx_govern_history(
        event INTEGER PRIMARY KEY, segment_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
        decision TEXT NOT NULL, evidence TEXT NOT NULL,
        recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE INDEX IF NOT EXISTS busx_govern_history_segment
                 ON busx_govern_history(segment_id,event)""")
    for name, table, cols in [
        ("relation_segment", "official_relations", "segment_id"),
        ("stop_occurrence", "busx_route_stops", "segment_id,position"),
        ("stop_station", "busx_route_stops", "station_id"),
        ("segment_line", "busx_segments", "line_id"),
        ("source_lookup", "busx_source_mapping", "entity_type,source,source_id,status"),
    ]:
        c.execute(f"CREATE INDEX IF NOT EXISTS busx_ix_{name} ON {table}({cols})")


def details(c):
    by_name = defaultdict(list)
    invalid = []
    for source, raw in c.execute("SELECT realtime_line_id,payload FROM verified_routes ORDER BY realtime_line_id"):
        try:
            route = validate(source, json.loads(raw))
            stops = route["stations"]
            if len(stops) < 2 or any(str(s["order"]) == "999" for s in stops):
                raise ValueError("special_stop")
            reverse=route.get("reverseDirection")
            if isinstance(reverse,dict) and str(reverse.get("lineId"))==source:
                raise ValueError("self_reverse_direction")
            by_name[route_name(route["line"]["name"])].append(
                (source, [norm(s["sn"]) for s in stops]))
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as e:
            invalid.append({"source_id": source, "reason": str(e)})
    return by_name, invalid


def govern(c, apply=False, current=None):
    """current is an explicitly selected complete official revision per segment."""
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    try:
        if apply:
            schemas(c)
        sources, invalid = details(c)
        segments = list(c.execute("""SELECT s.id,s.official_id,l.name,s.start_name,s.end_name,
                l.id,l.official_id FROM busx_segments s JOIN busx_lines l ON l.id=s.line_id"""))
        overlays = {}
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='busx_official_current'").fetchone():
            overlays = {sid: json.loads(raw) for sid, raw in c.execute(
                "SELECT segment_id,payload FROM busx_official_current")}
        for sid, revision in (current or {}).items():
            previous = overlays.get(sid)
            if previous and previous != revision and revision.get("supersedes") != digest(previous):
                raise ValueError("official revision does not supersede current fingerprint")
            overlays[sid] = revision
        if current is not None:
            catalog={r[0]:r for r in segments}
            for sid,r in current.items():
                segment=catalog.get(sid)
                if not segment or official_id(r["segment_id"])!=sid or segment[1]!=r["segment_id"]:
                    raise ValueError("unknown official segment in revision")
                if "line_id" in r and r["line_id"]!=segment[6]:
                    raise ValueError("parent line mismatch")
        stations = defaultdict(list)
        for oid, bid, name in c.execute("SELECT official_id,id,name FROM busx_stations"):
            stations[oid].append((bid, norm(name)))
        groups = defaultdict(lambda: defaultdict(set))
        flags = defaultdict(set)
        normalized_ids = defaultdict(Counter)
        for oid, raw in c.execute("SELECT segment_id,payload FROM official_relations"):
            try:
                r = json.loads(raw)
                pos = int(str(r["station_number"]))
                if not 1 <= pos < 999:
                    raise ValueError()
                raw_id = str(r.get("station_id") or "")
                label = norm(r["station_name"])
                st = raw_id.strip()
                # Normalize only an otherwise unresolved relation ID with an exact
                # canonical catalog identity and name. Never rewrite source rows.
                if (st != raw_id and raw_id not in stations and st not in ("", "0", "999")
                        and stations.get(st) == [("2026"+st, label)]):
                    normalized_ids[oid][(raw_id, st)] += 1
                else:
                    st = raw_id
                groups[oid][pos].add((st, label))
            except (ValueError, TypeError, KeyError, AttributeError):
                flags[oid].add("invalid_relation")
        claims = defaultdict(set)
        reports = []
        for sid, oid, name, start, end, line_id, line_oid in segments:
            options = groups[oid]
            revision = overlays.get(sid)
            reasons = set(flags[oid])
            evidence = {"segment_id": sid, "official_segment_id": oid, "official_line_id": line_oid,
                        "line_id":line_id, "name":name, "source_ids": [], "reasons": []}
            reports.append(evidence)
            if normalized_ids[oid] and not revision:
                evidence["normalized_station_ids"] = [
                    {"raw_id": raw, "canonical_id": st, "records": count}
                    for (raw, st), count in sorted(normalized_ids[oid].items())]
            if revision and revision.get("operating_status")=="retired":
                evidence.update(official_revision=revision,revision_sha256=digest(revision),
                                reasons=["official_retirement"])
                continue
            if revision:
                # Retain the complete official revision in the append-only log.
                evidence["official_revision"] = revision
                options = {i: {(s["station_id"], norm(s["station_name"]))}
                           for i, s in enumerate(revision["stops"], 1)}
                reasons.clear()
            if not oid or sid != "2026"+str(oid) or str(oid) in ("0", "999") or (
                    not line_oid or line_id != "2026"+str(line_oid) or str(line_oid) in ("0","999")):
                reasons.add("official_identity")
            if len(options) < 2 or set(options) != set(range(1, len(options)+1)):
                reasons.add("incomplete_sequence")
            if revision:
                evidence["revision_sha256"]=digest(revision)
            if not options:
                reasons.add("no_relations")
            for pos,opts in sorted(options.items()):
                for st,label in sorted(opts):
                    if st in ("","0","999") or stations.get(st)!=[("2026"+st,label)]:
                        evidence.setdefault("station_review",[]).append(
                            {"position":pos,"raw_station_id":st,"name":label})
                if len(opts)>1:
                    evidence.setdefault("conflict_positions",[]).append({"position":pos,"options":sorted(opts)})
            matches = []
            if not reasons:
                for source, names in sources[route_name(name)]:
                    evidence.setdefault("details_considered",[]).append(source)
                    if len(names) != len(options):
                        continue
                    ordered = []
                    for i, sn in enumerate(names, 1):
                        choices = [st for st, label in options[i] if label == sn]
                        if (len(choices) != 1 or choices[0] in ("", "0", "999")
                                or stations[choices[0]] != [("2026"+choices[0], sn)]):
                            break
                        ordered.append("2026"+choices[0])
                    else:
                        matches.append((source, ordered, names))
                        claims[source].add(sid)
                if revision and not sources[route_name(name)]:
                    # A complete operator-selected official export may stand alone for
                    # distinct endpoints. Loops still need independent ordered detail.
                    stops=revision["stops"]
                    names=[norm(s["station_name"]) for s in stops]
                    ids=[s["station_id"] for s in stops]
                    if (names[0]!=names[-1] and {norm(start),norm(end)}=={names[0],names[-1]}
                            and all(stations[i]==[("2026"+i,n)] for i,n in zip(ids,names))):
                        evidence.update(stations=["2026"+i for i in ids],endpoints=[names[0],names[-1]])
                    else:
                        reasons.add("official_sequence_review")
                elif len(matches) != 1:
                    reasons.add("no_unique_detail")
                elif {norm(start), norm(end)} != {matches[0][2][0], matches[0][2][-1]}:
                    reasons.add("endpoint_conflict")
            evidence["source_ids"] = [m[0] for m in matches]
            evidence["reasons"] = sorted(reasons)
            if not reasons and matches:
                source, ordered, names = matches[0]
                evidence.update(stations=ordered, endpoints=[names[0], names[-1]])
        published=defaultdict(list)
        for sid,pos,station in c.execute("""SELECT segment_id,position,station_id FROM busx_route_stops
                                            ORDER BY segment_id,position"""):
            published[sid].append((pos,station))
        for r in reports:
            sid = r["segment_id"]
            if current is not None and sid not in current:
                r["decision"] = "outside_revision"
                continue
            old = published[sid]
            if any(len(claims[s]) != 1 for s in r["source_ids"]):
                r["reasons"].append("competing_segment")
            new = list(enumerate(r.get("stations", []), 1))
            r["decision"] = "review" if r["reasons"] else (
                "confirmed" if new == old else "populated_conflict" if old else "recover")
            if not old and r["decision"] == "recover" and c.execute(
                    "SELECT 1 FROM busx_source_mapping WHERE entity_type='segment' AND busx_id=? AND status='verified'",
                    (sid,)).fetchone():
                r["decision"] = "review"
                r["reasons"].append("protected_direction")
            if r["reasons"]==["official_retirement"]:
                r["decision"]="retired"
            if apply:
                if current and sid in current:
                    c.execute("""CREATE TABLE IF NOT EXISTS busx_official_current(
                        segment_id TEXT PRIMARY KEY,payload TEXT NOT NULL)""")
                    c.execute("""INSERT INTO busx_official_current VALUES(?,?)
                        ON CONFLICT(segment_id) DO UPDATE SET payload=excluded.payload""",
                        (sid,json.dumps(current[sid],ensure_ascii=False)))
                    c.execute("CREATE TABLE IF NOT EXISTS busx_retired_segments(id TEXT PRIMARY KEY)")
                    if r["decision"]=="retired":
                        c.execute("INSERT OR IGNORE INTO busx_retired_segments VALUES(?)",(sid,))
                    elif r["decision"] in ("recover","confirmed"):
                        c.execute("DELETE FROM busx_retired_segments WHERE id=?",(sid,))
                if r["decision"] == "recover":
                    c.executemany("""INSERT INTO busx_route_stops
                        (segment_id,position,station_id,source,source_order,status)
                        VALUES(?,?,?,'official',?,'static_candidate')""",
                        ((sid, i, st, str(i)) for i, st in new))
                    c.execute("UPDATE busx_segments SET start_name=?,end_name=? WHERE id=?",
                              (*r["endpoints"], sid))
                if r["decision"] in ("populated_conflict","retired","review"):
                    c.execute("""UPDATE busx_source_mapping SET status='pending_validation'
                          WHERE entity_type='segment' AND source='chelaile'
                          AND busx_id=? AND status='verified'""", (sid,))
                fingerprint = digest(r)
                prev = c.execute("""SELECT fingerprint FROM busx_govern_history
                    WHERE segment_id=? ORDER BY event DESC LIMIT 1""", (sid,)).fetchone()
                if not prev or fingerprint != prev[0]:
                    c.execute("""INSERT INTO busx_govern_history
                        (segment_id,fingerprint,decision,evidence) VALUES(?,?,?,?)""",
                        (sid, fingerprint, r["decision"], json.dumps(r, ensure_ascii=False)))
        if apply:
            if c.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("foreign key failure")
            c.commit()
        else:
            c.rollback()
        return {"applied": apply, "counts": dict(Counter(r["decision"] for r in reports)),
                "invalid_details": invalid, "segments": reports}
    except BaseException:
        c.rollback()
        raise


def revisions(path):
    data = json.loads(path.read_text())
    result = {}
    for r in data:
        sid = official_id(r["segment_id"])
        if not isinstance(r["segment_id"], str) or sid in result or not isinstance(r["revision"], str) or not r["revision"].strip():
            raise ValueError("invalid or duplicate official revision")
        status=r.get("operating_status","current")
        if status not in ("retired","current"):
            raise ValueError("unknown operating status")
        if status=="retired":
            result[sid]=r
            continue
        if not isinstance(r["stops"], list) or not 2 <= len(r["stops"]) <= 998:
            raise ValueError("invalid revision count")
        for i, stop in enumerate(r["stops"], 1):
            if (type(stop["position"]) is not int or stop["position"] != i or not isinstance(stop["station_id"], str)
                    or not isinstance(stop["station_name"], str) or not norm(stop["station_name"])):
                raise ValueError("invalid revision stop")
            official_id(stop["station_id"])
        result[sid] = r
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--official-current", type=Path)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    mode = "rw" if a.apply else "ro"
    with (writer_lock(a.db) if a.apply else nullcontext()), closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode="+mode, uri=True)) as conn:
        print(json.dumps(govern(conn, a.apply, revisions(a.official_current)
                                if a.official_current else None), ensure_ascii=False))
