"""Offline recovery of conflicting station sequences from observed journeys.

This is a separate candidate report, NOT an approved publication document.
Vehicle identity and event meanings are assumptions pending source validation.
No original data or baseline report is modified.
"""
import argparse
import datetime as dt
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from analyze import atomic_json
from journeys import observed_candidates
from event_conflicts import filter_for_analysis
from paths import paths
from reconcile import norm


def group_stations(rows):
    groups = defaultdict(lambda: defaultdict(set))
    for seg, pos, sid, name, pid in rows:
        try:
            n = int(pos)
        except (ValueError, TypeError):
            continue
        if n > 0 and all((seg, sid, name, pid)):
            groups[seg][n].add((sid, pid, name))
    return groups


def vehicle_rows(records):
    groups = defaultdict(set)
    for v, d, s, k, stamp in records:
        if not v or not s or d not in ("1", "2") or k not in ("1", "2"):
            continue
        try:
            t = dt.datetime.fromisoformat(stamp)
        except (ValueError, TypeError):
            continue
        if t.tzinfo is None:
            groups[v, d, t.date()].add((t, s, k))
    return {key: sorted(rows) for key, rows in groups.items()}


def position_maps(g, origin, destination):
    if len(g) < 2 or sorted(g) != list(range(1, len(g) + 1)):
        return None
    maps = []
    for n in sorted(g):
        m = defaultdict(set)
        for sid, pid, name in g[n]:
            if n == 1 and norm(name) != norm(origin):
                continue
            if n == len(g) and norm(name) != norm(destination):
                continue
            m[sid].add(pid)
        if not m:
            return None
        maps.append(m)
    return maps


def match(maps, rows):
    path = []
    evidence = []
    start = last = None
    for t, s, k in rows:
        if s in maps[0] and k == "2":
            path = []
            if len(maps[0][s]) == 1:
                path = [(s, next(iter(maps[0][s])))]
                start = last = t
                evidence = [(t.isoformat(), s, k)]
            continue
        if not path:
            continue
        if t <= last or t - start > dt.timedelta(hours=4):
            path = []
            continue
        if s == path[-1][0]:
            continue
        options = maps[len(path)].get(s, set())
        if not options:
            path = []
            continue
        if k != "1":
            continue
        if len(options) != 1:
            path = []
            continue
        path.append((s, next(iter(options))))
        evidence.append((t.isoformat(), s, k))
        last = t
        if len(path) == len(maps):
            if len({p[0] for p in path}) == len(path):
                yield tuple(path), tuple(evidence)
            path = []


def claim_key(lid, journey):
    return (lid, journey["vehicle"], journey["direction"],
            tuple(journey["evidence"][0]))


def recover(stage, events, baseline):
    filter_for_analysis(events)
    if baseline.get("status") != "candidate_only":
        raise ValueError("expected baseline candidate report")
    for kind, key in (("lines", "line_snapshot"), ("relations", "relation_snapshot")):
        row = stage.execute("SELECT digest FROM active_snapshots WHERE kind=?", (kind,)).fetchone()
        if not row or row[0] != baseline.get(key):
            raise ValueError("snapshot mismatch")
    start, end = baseline["start"], baseline["end_exclusive"]
    if dt.date.fromisoformat(start) >= dt.date.fromisoformat(end):
        raise ValueError("invalid date window")
    bounds = list(events.execute(
        "SELECT min(event_time),max(event_time),count(*) FROM events WHERE event_time>=? AND event_time<?",
        (start, end)).fetchone())
    if bounds != baseline["observed_event_bounds"]:
        raise ValueError("event bounds/count changed; regenerate baseline")
    by_line = defaultdict(list)
    claims = defaultdict(set)
    original = set()
    for i, r in enumerate(baseline["directions"]):
        lid = r["official_id"]
        by_line[lid].append((i, r))
        for j in r["journeys"]:
            key = claim_key(lid, j)
            claims[key].add(i)
            original.add((i, key))
    found = {}
    digest = baseline["relation_snapshot"]
    for lid, targets in by_line.items():
        if not any(r["status"] == "missing_path" for _, r in targets):
            continue
        records = events.execute(
            """SELECT vehicle,direction,station,event_type,event_time FROM events
               WHERE line_id=? AND event_time>=? AND event_time<? ORDER BY event_time""",
            (lid, start, end)).fetchall()
        groups = group_stations(stage.execute(
            """SELECT segment_id,position,event_station_id,label,physical_source_id
               FROM station_observations WHERE digest=? AND official_id=?""", (digest, lid)))
        vehicles = vehicle_rows(records)
        for i, r in targets:
            if r["status"] != "missing_path":
                # Recompute strict claims even if the baseline had already removed
                # them because of ambiguity. This is intentionally conservative.
                if r["status"] in ("candidate", "ambiguous_journey", "ambiguous_path"):
                    sequences = {tuple(s["event_station_id"] for s in p["stops"])
                                 for p in paths(stage, lid, r["origin"], r["destination"])}
                    for seq in sequences:
                        if len(seq) >= 2 and len(set(seq)) == len(seq):
                            for j in observed_candidates(records, seq):
                                claims[claim_key(lid, j)].add(i)
                continue
            candidates = defaultdict(dict)
            for seg, g in groups.items():
                maps = position_maps(g, r["origin"], r["destination"])
                if maps is None:
                    continue
                for (v, d, day), rows in vehicles.items():
                    for path, evidence in match(maps, rows):
                        key = (lid, v, d, evidence[0])
                        item = candidates[d, path].setdefault(key, {
                            "vehicle": v, "direction": d, "date": day.isoformat(),
                            "departure": evidence[0][0], "evidence": evidence,
                            "segments": set()})
                        item["segments"].add(seg)
                        claims[key].add(i)
            found[i] = candidates
    counts = Counter()
    directions = []
    for i, candidates in sorted(found.items()):
        r = baseline["directions"][i]
        row = {k: r[k] for k in ("official_id", "origin", "destination")}
        row["paths"] = []
        for (d, path), journeys in sorted(candidates.items()):
            clean = []
            for key, j in sorted(journeys.items()):
                if len(claims[key]) == 1:
                    clean.append(dict(j, segments=sorted(j["segments"])))
                else:
                    counts["ambiguous_candidate_claims"] += 1
            row["paths"].append({"direction": d, "stations": path, "journeys": clean,
                                 "ambiguous_removed": len(journeys) - len(clean)})
        if not candidates:
            status = "unresolved"
        elif len(candidates) != 1:
            status = "multiple_paths"
        elif not row["paths"][0]["journeys"]:
            status = "ambiguous_journeys"
        else:
            status = "unique_candidate"
            n = len(row["paths"][0]["journeys"])
            counts["unique_candidate_journeys"] += n
            if n >= 2:
                counts["at_least_two_journeys"] += 1
        row["status"] = status
        counts[status] += 1
        directions.append(row)
    counts["ambiguous_event_keys"] = sum(len(v) > 1 for v in claims.values())
    counts["baseline_claims_now_ambiguous"] = sum(len(claims[key]) > 1 for _, key in original)
    return {"schema": 1, "status": "recovery_candidate_only",
            "start": start, "end_exclusive": end,
            "line_snapshot": baseline["line_snapshot"], "relation_snapshot": digest,
            "observed_event_bounds": bounds, "counts": dict(counts), "directions": directions,
            "ambiguous_claim_keys": [list(key) for key, targets in sorted(claims.items()) if len(targets)>1]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("stage", "events", "baseline", "output"):
        p.add_argument("--" + k, type=Path, required=True)
    a = p.parse_args()
    inputs = [a.stage.resolve(), a.events.resolve(), a.baseline.resolve()]
    if a.output.resolve() in inputs or a.output.exists():
        p.error("output must be a new separate file")
    raw = a.baseline.read_bytes()
    with closing(sqlite3.connect(inputs[0].as_uri() + "?mode=ro", uri=True)) as stage, closing(
            sqlite3.connect(inputs[1].as_uri() + "?mode=ro", uri=True)) as events:
        stage.execute("BEGIN")
        events.execute("BEGIN")
        report = recover(stage, events, json.loads(raw))
    report["baseline_sha256"] = hashlib.sha256(raw).hexdigest()
    atomic_json(a.output, report)
    print(json.dumps(report["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
