import datetime as dt
import sqlite3
import unittest

from recover_paths import group_stations, position_maps, match, vehicle_rows, recover


class RecoveryTests(unittest.TestCase):
    def fixture(self, competing=False):
        stage = sqlite3.connect(":memory:")
        events = sqlite3.connect(":memory:")
        self.addCleanup(stage.close)
        self.addCleanup(events.close)
        stage.executescript("""
        CREATE TABLE active_snapshots(kind TEXT,digest TEXT);
        INSERT INTO active_snapshots VALUES('lines','L'),('relations','R');
        CREATE TABLE station_observations(digest TEXT,official_id TEXT,segment_id TEXT,
          position TEXT,event_station_id TEXT,label TEXT,physical_source_id TEXT);
        """)
        rows = [
            ("R","10","X","1","a","A","pa"),
            ("R","10","X","2","b","B","pb"),
            ("R","10","X","2","c","C","pc"),
            ("R","10","X","3","z","Z","pz"),
        ]
        if competing:
            rows.append(("R","10","X","1","a","Alias A","pa"))
        stage.executemany("INSERT INTO station_observations VALUES(?,?,?,?,?,?,?)", rows)
        events.execute("CREATE TABLE events(line_id TEXT,vehicle TEXT,direction TEXT,station TEXT,event_type TEXT,event_time TEXT)")
        event_rows = [
            ("10","bus1","1","a","2","2026-12-04 09:00:00"),
            ("10","bus1","1","b","1","2026-12-04 09:05:00"),
            ("10","bus1","1","z","1","2026-12-04 09:10:00"),
            ("10","bus2","1","a","2","2026-12-04 10:00:00"),
            ("10","bus2","1","b","1","2026-12-04 10:05:00"),
            ("10","bus2","1","z","1","2026-12-04 10:10:00"),
        ]
        events.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)", event_rows)
        directions = [{"official_id":"10","origin":"A","destination":"Z","status":"missing_path","journeys":[]}]
        if competing:
            directions.append(dict(directions[0],origin="Alias A"))
        baseline = {"status":"candidate_only","line_snapshot":"L","relation_snapshot":"R",
                    "start":"2026-12-04","end_exclusive":"2026-12-05",
                    "observed_event_bounds":["2026-12-04 09:00:00","2026-12-04 10:10:00",6],
                    "directions":directions}
        return stage,events,baseline

    def test_conflicting_station_resolved_by_full_trip(self):
        stage,events,base = self.fixture()
        out = recover(stage,events,base)
        self.assertEqual(out["status"],"recovery_candidate_only")
        self.assertEqual(out["counts"]["unique_candidate"],1)
        self.assertEqual(out["counts"]["unique_candidate_journeys"],2)
        self.assertEqual(out["counts"]["at_least_two_journeys"],1)
        self.assertEqual(out["directions"][0]["paths"][0]["stations"],
                         (("a","pa"),("b","pb"),("z","pz")))

    def test_alias_claim_not_counted_twice(self):
        stage,events,base = self.fixture(competing=True)
        out = recover(stage,events,base)
        self.assertEqual(out["counts"]["ambiguous_event_keys"],2)
        self.assertEqual(out["counts"]["ambiguous_candidate_claims"],4)
        self.assertEqual(out["counts"]["ambiguous_journeys"],2)
        self.assertNotIn("unique_candidate_journeys",out["counts"])

    def test_reject_changed_snapshot_or_count(self):
        stage,events,base = self.fixture()
        with self.assertRaises(ValueError):
            recover(stage,events,dict(base,line_snapshot="other"))
        with self.assertRaises(ValueError):
            recover(stage,events,dict(base,observed_event_bounds=["x","y",0]))

    def test_station_name_alias_preserves_identity(self):
        g = group_stations([
            ("s","1","a","A","p"),("s","2","b","B","q"),
            ("s","2","b","Old B","q"),("s","3","z","Z","r")])["s"]
        m = position_maps(g,"A","Z")
        self.assertEqual(m[1]["b"],{"q"})
        stamp = dt.datetime.fromisoformat("2026-12-04T09:00:00")
        rows = [(stamp,"a","2"),(stamp+dt.timedelta(minutes=1),"b","1"),
                (stamp+dt.timedelta(minutes=2),"z","1")]
        self.assertEqual(len(list(match(m,rows))),1)
        g[2].add(("b","different-platform","B"))
        self.assertEqual(list(match(position_maps(g,"A","Z"),rows)),[])

    def test_incomplete_and_wrong_vehicle_not_joined(self):
        rows = [
            ("v1","1","a","2","2026-12-04 09:00:00"),
            ("v2","1","b","1","2026-12-04 09:05:00"),
            ("v1","1","z","1","2026-12-04 09:10:00")]
        g = group_stations([("s","1","a","A","p"),("s","2","b","B","q"),
                            ("s","3","z","Z","r")])["s"]
        maps = position_maps(g,"A","Z")
        self.assertFalse(any(list(match(maps,r)) for r in vehicle_rows(rows).values()))

    def test_baseline_conflict_is_reported(self):
        stage,events,base = self.fixture(competing=True)
        base["directions"][1]["status"] = "candidate"
        base["directions"][1]["journeys"] = [{
            "vehicle":"bus1","direction":"1",
            "evidence":[["2026-12-04T09:00:00","a","2"]]}]
        out = recover(stage,events,base)
        self.assertEqual(out["counts"]["baseline_claims_now_ambiguous"],1)
        self.assertEqual(out["counts"]["unique_candidate_journeys"],1)


if __name__ == "__main__":
    unittest.main()
