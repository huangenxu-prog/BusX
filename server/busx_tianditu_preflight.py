"""Read-only Tianditu line-level dossier preflight and bounded API probe.

No production writes, no external station ID substitution, no raw API archive.
Default execution is offline. Probe only against an authorized key.
"""
import argparse
import collections
import getpass
import json
import pathlib
import re
import sqlite3
import time
import unicodedata
import urllib.parse
import urllib.request


def norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).casefold()


def load_targets(path):
    uri = pathlib.Path(path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""
          SELECT id,line_id,segment_id,line_name,origin_name,destination_name
          FROM dossiers d
          WHERE NOT EXISTS (SELECT 1 FROM stops s WHERE s.dossier_id=d.id)
          AND NOT EXISTS (SELECT 1 FROM pending p WHERE p.dossier_id=d.id
                          AND p.reason='catalogue_retired')
          ORDER BY id
        """).fetchall()
    groups = collections.defaultdict(list)
    unresolved = 0
    for did, lid, seg, name, origin, dest in rows:
        if not all(norm(v) for v in (name, origin, dest)):
            unresolved += 1
            continue
        groups[name.strip()].append((did, lid, seg, origin, dest))
    return groups, len(rows), unresolved


def matches(name, origin, dest, detail):
    stops = detail.get("station")
    if not isinstance(stops, list) or len(stops) < 2:
        return False
    if not all(isinstance(s, dict) and norm(s.get("name")) for s in stops):
        return False
    try:
        if int(detail.get("stationnum")) != len(stops):
            return False
    except (TypeError, ValueError):
        return False
    first, last = norm(stops[0]["name"]), norm(stops[-1]["name"])
    if (first, last) != (norm(origin), norm(dest)):
        return False
    label = norm(detail.get("linename"))
    suffix = "(" + first + "-" + last + ")"
    if label.endswith(suffix):
        label = label[:-len(suffix)]
    return label == norm(name)


class Probe:
    def __init__(self, key, budget):
        self.key, self.budget, self.used = key, budget, 0

    def get(self, path, kind, data):
        if self.used >= self.budget:
            raise RuntimeError("request budget exhausted")
        self.used += 1
        query = urllib.parse.urlencode({
            "type": kind, "postStr": json.dumps(data, ensure_ascii=False),
            "tk": self.key,
        })
        try:
            with urllib.request.urlopen(
                "https://api.tianditu.gov.cn/" + path + "?" + query,
                timeout=20,
            ) as r:
                raw = r.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError("response too large")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("unexpected response")
            return result
        except Exception as exc:
            # Do not print a request URL: it includes the key.
            raise RuntimeError("API request failed: " + type(exc).__name__) from None
        finally:
            time.sleep(0.4)

    def search(self, name):
        d = self.get("v2/search", "query", {
            "keyWord": name, "level": 12,
            "mapBound": "119.8,29.2,121.3,30.5",
            "queryType": 1, "start": 0, "count": 50,
        })
        if str(d.get("status", {}).get("infocode")) != "1000":
            raise RuntimeError("search status not successful")
        rows = d.get("lineData", [])
        if not isinstance(rows, list):
            raise RuntimeError("unexpected lineData")
        ids = list(dict.fromkeys(str(x["uuid"]) for x in rows
                                if isinstance(x, dict) and x.get("uuid")))
        # Full page is potentially truncated; never treat it as exhaustive.
        return ids, len(rows) >= 50

    def detail(self, uid):
        d = self.get("transit", "busline", {"uuid": uid})
        d = d.get("lineinfo", d)
        if not isinstance(d, dict) or not isinstance(d.get("station"), list):
            raise RuntimeError("line detail missing")
        return d


def self_test():
    d = {"linename": "8路(斗门-医院)", "stationnum": 2,
         "station": [{"name": "斗门"}, {"name": "医院"}]}
    assert matches("8路", "斗门", "医院", d)
    assert not matches("8路", "医院", "斗门", d)
    assert not matches("8支", "斗门", "医院", d)
    assert not matches("8路(区间)", "斗门", "医院", d)
    assert not matches("8路", "斗门", "医院", dict(d, stationnum=3))
    print("MATCH_RULE_SELF_TEST_OK")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dossier", type=pathlib.Path)
    p.add_argument("--probe", action="store_true")
    p.add_argument("--limit", type=int, default=3, choices=range(1, 11))
    p.add_argument("--budget", type=int, default=15, choices=range(1, 31))
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        self_test()
        if not a.dossier:
            return
    if not a.dossier or not a.dossier.is_file():
        p.error("provide existing dossier SQLite file")
    groups, missing, unresolved = load_targets(a.dossier)
    print(json.dumps({"missing_directions": missing, "search_names": len(groups),
                      "unresolved_names_or_endpoints": unresolved,
                      "mode": "probe" if a.probe else "offline"}, ensure_ascii=False))
    if not a.probe:
        return
    probe = Probe(getpass.getpass("Tianditu key: ").strip(), a.budget)
    if not probe.key:
        p.error("empty key")
    counts = collections.Counter()
    details = {}
    try:
        for name, targets in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:a.limit]:
            ids, truncated = probe.search(name)
            missing_ids = [u for u in ids if u not in details]
            if truncated or probe.used + len(missing_ids) > probe.budget:
                counts["incomplete_search"] += len(targets)
                continue
            for uid in missing_ids:
                details[uid] = probe.detail(uid)
            for did, lid, seg, origin, dest in targets:
                candidates = [u for u in ids if matches(name, origin, dest, details[u])]
                status = {0: "no_exact_match", 1: "unique_name_endpoint_candidate"}.get(
                    len(candidates), "ambiguous")
                counts[status] += 1
                print(json.dumps({"dossier_id": did, "status": status,
                                  "candidate_count": len(candidates)}, ensure_ascii=False))
    except RuntimeError as exc:
        print("PROBE_STOPPED", str(exc))
    finally:
        print(json.dumps({"requests": probe.used, "results": dict(counts),
                          "production_writes": 0, "raw_external_records_saved": 0},
                         ensure_ascii=False))


if __name__ == "__main__":
    main()
