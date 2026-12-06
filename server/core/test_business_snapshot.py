import datetime as dt
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from ingest import open_stage,import_snapshot
from analyze import analyze,atomic_json
from recover_paths import recover
from business_snapshot import build,materialize,update
from business_query import metadata,search,detail,observations

class BusinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.stage=open_stage(self.root/"stage.db")
        self.addCleanup(self.stage.close)
        self.events=sqlite3.connect(":memory:")
        self.addCleanup(self.events.close)
        self.events.execute("CREATE TABLE events(line_id TEXT,vehicle TEXT,direction TEXT,station TEXT,event_type TEXT,event_time TEXT)")
        lines=[dict(line_id="10",line_name="10路",line_up="A-Z"),dict(line_id="11",line_name="11路",line_up="A-Z")]
        rel=[]
        for lid in ("10","11"):
            for pos,sid,label in [(1,"a","A"),(2,"b","B"),(3,"z","Z")]+([(2,"c","C")] if lid=="11" else []):
                rel.append(dict(line_id=lid,segmentid="x",station_number=str(pos),station_dual_order=sid,station_id="p"+sid,station_name=label))
            for h in (9,10):
                for minute,sid,k in [(0,"a","2"),(5,"b","1"),(10,"z","1")]:
                    self.events.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",(lid,"v"+str(h),"1",sid,k,f"2026-12-04 {h:02d}:{minute:02d}:00"))
        import_snapshot(self.stage,"lines",json.dumps(lines).encode())
        import_snapshot(self.stage,"relations",json.dumps(rel).encode())
        self.base=analyze(self.stage,self.events,"2026-12-04","2026-12-05")
        self.rec=recover(self.stage,self.events,self.base)
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_strict_and_recovered_queries(self):
        meta=build(self.db,self.stage,self.base,self.rec)
        self.assertEqual(meta["counts"]["journeys"],4)
        self.assertEqual(meta["counts"]["directions"],2)
        self.assertEqual(meta["counts"]["observations"],12)
        self.assertEqual(metadata(self.db)["publication"],"disabled")
        a=search(self.db,"10路")[0];b=search(self.db,"11路")[0]
        self.assertEqual(a["method"],"strict")
        self.assertEqual(b["method"],"recovered")
        self.assertEqual([s["label"] for s in detail(self.db,b["id"])["stops"]],["A","B","Z"])
        self.assertEqual(observations(self.db,b["id"],2,"2026-12-04")["samples"][0]["observed_at"],"2026-12-04T09:05:00")
        self.assertEqual(observations(self.db,b["id"],9,"2026-12-04")["status"],"unknown_stop")
        with self.assertRaises(ValueError):observations(self.db,b["id"],1,"2026-12-05")
        self.assertEqual(search(self.db,"不存在"),[])

    def test_aliases_preserve_identity_and_search(self):
        self.stage.execute("INSERT INTO route_endpoints VALUES(?,?,?,?,?)",
            (self.base["line_snapshot"],"11","旧11路","A","Z"))
        self.stage.execute("INSERT INTO station_observations VALUES(?,?,?,?,?,?,?)",
            (self.base["relation_snapshot"],"11","b","旧B","x","2","pb"))
        # Same physical ID and event ID, same segment and position.
        self.rec=recover(self.stage,self.events,self.base)
        meta=build(self.db,self.stage,self.base,self.rec)
        self.assertEqual(meta["counts"]["journeys"],4)
        self.assertEqual(meta["counts"]["directions"],2)
        self.assertEqual(meta["counts"]["directions_with_route_label_variants"],1)
        self.assertEqual(meta["counts"]["directions_with_station_label_variants"],1)
        row=search(self.db,"旧11路")[0]
        self.assertEqual(row["id"],search(self.db,"11路")[0]["id"])
        self.assertEqual(set(row["labels"]),{"11路","旧11路"})
        self.assertEqual(set(detail(self.db,row["id"])["stops"][1]["labels"]),{"B","旧B"})

    def test_different_station_identity_not_merged(self):
        self.stage.execute("INSERT INTO station_observations VALUES(?,?,?,?,?,?,?)",
            (self.base["relation_snapshot"],"11","b","B","x","2","different-platform"))
        self.rec=recover(self.stage,self.events,self.base)
        meta=build(self.db,self.stage,self.base,self.rec)
        self.assertEqual(meta["counts"]["directions"],1)
        self.assertEqual(search(self.db,"11路"),[])

    def test_same_label_different_official_id_not_merged(self):
        self.stage.execute("INSERT INTO route_endpoints VALUES(?,?,?,?,?)",
            (self.base["line_snapshot"],"11","10路","A","Z"))
        build(self.db,self.stage,self.base,self.rec)
        rows=search(self.db,"10路")
        self.assertEqual({r["official_id"] for r in rows},{"10","11"})
        self.assertEqual(len({r["id"] for r in rows}),2)

    def test_exact_conflict_exclusion(self):
        j=self.base["directions"][0]["journeys"][0]
        self.rec["ambiguous_claim_keys"]=[["10",j["vehicle"],j["direction"],j["evidence"][0]]]
        self.rec["counts"]["ambiguous_event_keys"]=1
        meta=build(self.db,self.stage,self.base,self.rec)
        self.assertEqual(meta["counts"]["journeys"],3)
        self.assertEqual(meta["counts"]["conflict_excluded"],1)

    def test_reject_old_report(self):
        self.rec.pop("ambiguous_claim_keys")
        with self.assertRaises(ValueError):build(self.db,self.stage,self.base,self.rec)

    def test_reject_mismatched_window(self):
        self.rec["start"]="2026-12-03"
        with self.assertRaises(ValueError):build(self.db,self.stage,self.base,self.rec)

    def test_atomic_output(self):
        run=self.root/"run"
        run.mkdir()
        with sqlite3.connect(run/"stage.db") as dst:self.stage.backup(dst)
        atomic_json(run/"analysis.json",self.base)
        atomic_json(run/"recovery.json",self.rec)
        dest=self.root/"output"/"candidate.db"
        self.assertEqual(materialize(run,dest)["counts"]["journeys"],4)
        with self.assertRaises(ValueError):materialize(run,dest)
        with self.assertRaises(ValueError):materialize(run,run/"stage.db")
        with sqlite3.connect(dest) as c:self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        root=self.root/"catalogue"
        first=update(run,root)
        self.assertTrue((root/first["database"]).is_file())
        self.rec.pop("ambiguous_claim_keys")
        atomic_json(run/"recovery.json",self.rec)
        with self.assertRaises(ValueError):update(run,root)
        self.assertEqual(json.loads((root/"latest.json").read_text()),first)

if __name__=="__main__":unittest.main()
