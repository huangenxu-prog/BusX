"""Synthetic SQLite fixtures and injected upstream responses; no city database."""
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from busx_api import dispatch
from busx_approve import approve
from busx_approve_stop import approve_stop
from busx_arrivals import ArrivalCache, resolve_target
from busx_backup import transfer
from busx_govern import digest, govern, revisions
from busx_sync import sync
from test_busx_arrivals import fixture, response, SOURCE, SEG, A, B


def catalog():
    c = fixture()
    c.executescript("""
    ALTER TABLE busx_lines ADD COLUMN official_id TEXT;
    UPDATE busx_lines SET official_id='1';
    ALTER TABLE busx_segments ADD COLUMN start_name TEXT;
    ALTER TABLE busx_segments ADD COLUMN end_name TEXT;
    ALTER TABLE busx_segments ADD COLUMN status TEXT DEFAULT 'candidate';
    UPDATE busx_segments SET start_name='乙',end_name='甲';
    ALTER TABLE busx_route_stops ADD COLUMN source TEXT;
    ALTER TABLE busx_route_stops ADD COLUMN source_order TEXT;
    ALTER TABLE busx_route_stops ADD COLUMN status TEXT;
    CREATE TABLE realtime_lines(line_id TEXT PRIMARY KEY);
    INSERT INTO realtime_lines VALUES('test-source');
    """)
    return c


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.c=catalog()
        self.addCleanup(self.c.close)
        self.detail=json.loads(self.c.execute("SELECT payload FROM verified_routes").fetchone()[0])

    def empty(self):
        self.c.execute("DELETE FROM busx_route_stops")
        self.c.commit()

    def add_rel(self,pos,oid,name,n=1):
        raw=json.dumps(dict(station_id=oid,station_number=pos,station_name=name))
        self.c.executemany("INSERT INTO official_relations VALUES('10',?)",[(raw,)]*n)
        self.c.commit()

    def row(self,apply=False):
        return govern(self.c,apply)["segments"][0]

    def test_conflicting_history_count_and_reverse(self):
        self.empty()
        self.add_rel(1,"102","乙",20)
        original=list(self.c.execute("SELECT * FROM official_relations"))
        self.assertEqual(self.row()["decision"],"recover")
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0],0)
        self.assertEqual(self.row(True)["stations"],[A,B])
        self.assertEqual(list(self.c.execute("SELECT * FROM official_relations")),original)
        self.assertEqual(tuple(self.c.execute("SELECT start_name,end_name FROM busx_segments").fetchone()),("甲","乙"))
        self.assertTrue(approve(self.c,SOURCE,SEG,True)["applied"])
        self.assertEqual(self.row(True)["decision"],"confirmed")
        self.row(True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_govern_history").fetchone()[0],2)

    def test_ids_and_name_ambiguity(self):
        self.empty()
        self.c.execute("INSERT INTO busx_stations VALUES('001','2026001','甲',29.9,120.6)")
        self.add_rel(1,"001","甲")
        self.assertEqual(self.row()["decision"],"review")
        self.c.execute("UPDATE busx_segments SET id='wrong'")
        self.c.commit()
        self.assertIn("official_identity",self.row()["reasons"])

    def test_relation_id_whitespace_recovery_preserves_raw(self):
        self.empty()
        self.c.execute("DELETE FROM official_relations")
        self.add_rel(1," 101 ","甲")
        self.add_rel(1,"101","甲")
        self.add_rel(2,"102 ","乙")
        original=list(self.c.execute("SELECT * FROM official_relations"))
        preview=self.row()
        self.assertEqual(preview["decision"],"recover")
        self.assertEqual(preview["stations"],[A,B])
        self.assertEqual(len(preview["normalized_station_ids"]),2)
        self.assertEqual(self.row(True)["decision"],"recover")
        self.assertEqual(list(self.c.execute("SELECT * FROM official_relations")),original)
        self.assertEqual(self.row(True)["decision"],"confirmed")

    def test_relation_id_whitespace_name_conflict_preserved(self):
        self.empty()
        self.c.execute("DELETE FROM official_relations")
        self.add_rel(1,"102 ","甲")
        self.add_rel(2,"102","乙")
        r=self.row()
        self.assertEqual(r["decision"],"review")
        self.assertNotIn("normalized_station_ids",r)

    def test_relation_id_whitespace_existing_raw_identity_preserved(self):
        self.empty()
        self.c.execute("DELETE FROM official_relations")
        self.c.execute("INSERT INTO busx_stations VALUES('101 ','2026101 ','甲',29.9,120.6)")
        self.add_rel(1,"101 ","甲")
        self.add_rel(2,"102","乙")
        r=self.row()
        self.assertNotIn("normalized_station_ids",r)
        self.assertEqual(r["stations"],["2026101 ",B])

    def test_relation_id_whitespace_does_not_merge_distinct_ids(self):
        self.empty()
        self.c.execute("DELETE FROM official_relations")
        self.c.execute("INSERT INTO busx_stations VALUES('001','2026001','甲',29.9,120.6)")
        self.add_rel(1,"101 ","甲")
        self.add_rel(1,"001 ","甲")
        self.add_rel(2,"102 ","乙")
        self.assertEqual(self.row()["decision"],"review")

    def test_loop_and_repeated_occurrence(self):
        self.empty()
        self.detail["stations"].append(dict(self.detail["stations"][0],order=3))
        self.detail["line"].update(endSn="甲",stationsNum=3)
        self.c.execute("UPDATE verified_routes SET payload=?",(json.dumps(self.detail),))
        self.c.execute("UPDATE busx_segments SET start_name='甲',end_name='甲'")
        self.add_rel(3,"101","甲")
        self.assertEqual(self.row(True)["stations"],[A,B,A])
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_route_stops WHERE station_id=?",(A,)).fetchone()[0],2)

    def test_gap_placeholder_bad_json(self):
        self.empty()
        self.add_rel(999,"101","甲")
        self.c.execute("INSERT INTO official_relations VALUES('10','{')")
        self.c.execute("DELETE FROM official_relations WHERE payload LIKE '%102%'")
        self.c.commit()
        self.assertEqual(set(self.row()["reasons"]),{"incomplete_sequence","invalid_relation"})

    def test_competing_segments(self):
        self.empty()
        self.c.execute("INSERT INTO busx_segments SELECT '202611','11',line_id,start_name,end_name,status FROM busx_segments")
        self.c.execute("INSERT INTO official_relations SELECT '11',payload FROM official_relations WHERE segment_id='10'")
        self.c.commit()
        self.assertEqual(govern(self.c,True)["counts"],{"review":2})

    def test_atomic_rollback(self):
        self.empty()
        self.c.execute("""CREATE TRIGGER reject_stop BEFORE INSERT ON busx_route_stops
            WHEN NEW.position=2 BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            govern(self.c,True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0],0)
        self.assertIsNone(self.c.execute("SELECT name FROM sqlite_master WHERE name='busx_govern_history'").fetchone())

    def test_official_revision_conflict_and_replay(self):
        approve(self.c,SOURCE,SEG,True)
        doc=dict(revision="export-a",segment_id="10",stops=[
            dict(position=1,station_id="102",station_name="乙"),
            dict(position=2,station_id="101",station_name="甲")])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"revision.json"
            path.write_text(json.dumps([doc]))
            self.assertEqual(govern(self.c,True,revisions(path))["counts"],{"review":1})
        self.assertEqual(self.row()["decision"],"review")
        self.assertEqual(self.c.execute("SELECT status FROM busx_source_mapping").fetchone()[0],"pending_validation")
        with self.assertRaises(ValueError):
            govern(self.c,True,{SEG:dict(doc,revision="b")})
        govern(self.c,True,{SEG:dict(doc,revision="b",supersedes=digest(doc))})
        with self.assertRaises(ValueError):
            approve(self.c,SOURCE,SEG,True)
        self.assertEqual(self.c.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0],2)

    def test_sync_unchanged_and_changed(self):
        approve(self.c,SOURCE,SEG,True)
        approve_stop(self.c,SOURCE,SEG,1,A,"a",True)
        def update():
            return sync(self.c,[SOURCE],lambda _:self.detail,ttl=0)
        self.detail["buses"]=[]
        self.assertEqual(update()["updated"],1)
        self.assertIsNotNone(resolve_target(self.c,SEG,1))
        self.detail["stations"][0]["wgsLat"]+=0.00001
        update()
        self.assertIsNone(resolve_target(self.c,SEG,1))
        approve(self.c,SOURCE,SEG,True)
        self.assertIsNone(resolve_target(self.c,SEG,1))
        approve_stop(self.c,SOURCE,SEG,1,A,"a",True)
        self.assertIsNotNone(resolve_target(self.c,SEG,1))

    def test_batch_target_order_duplicates_and_isolation(self):
        approve(self.c,SOURCE,SEG,True)
        approve_stop(self.c,SOURCE,SEG,1,A,"a",True)
        calls=[]
        def getter(target):
            calls.append(target)
            r=response()
            r["targetOrder"]=2
            return r
        cache=ArrivalCache(getter,lambda:0,lambda:1000)
        def run():
            return dispatch(self.c,"/v1/arrivals/batch",{"target":[SEG+",1",SEG+",2",SEG+",1"]},arrival_cache=cache)[1]["items"]
        before=dispatch(self.c,"/v1/segments/"+SEG,{})
        result=run()
        self.assertEqual([r["status"] for r in result],["unavailable","not_verified","unavailable"])
        self.assertEqual(run()[0]["status"],"refresh_pending")
        self.assertEqual(len(calls),1)
        self.assertEqual(before,dispatch(self.c,"/v1/segments/"+SEG,{}))
        with self.assertRaises(ValueError):
            dispatch(self.c,"/v1/arrivals/batch",{"target":[SEG+",1"]*11},arrival_cache=cache)

    def test_retired_line_is_archived_and_static_preserved(self):
        self.c.execute("ALTER TABLE busx_lines ADD COLUMN status TEXT")
        approve(self.c,SOURCE,SEG,True)
        rev=dict(segment_id="10",revision="official-ended",operating_status="retired")
        self.assertEqual(govern(self.c,True,{SEG:rev})["counts"],{"retired":1})
        self.assertEqual(dispatch(self.c,"/v1/lines",{})[1]["items"],[])
        self.assertEqual(dispatch(self.c,"/v1/stations/"+A+"/routes",{})[1]["items"],[])
        archive=dispatch(self.c,"/v1/segments/"+SEG,{})[1]
        self.assertTrue(archive["official_retirement"])
        self.assertEqual(len(archive["stations"]),2)
        with self.assertRaises(ValueError):
            approve(self.c,SOURCE,SEG,True)

    def test_two_lines_keep_their_own_predictions(self):
        approve(self.c,SOURCE,SEG,True)
        approve_stop(self.c,SOURCE,SEG,1,A,"a",True)
        other="other-source"
        self.c.execute("INSERT INTO busx_lines(id,name,official_id) VALUES('20262','21路','2')")
        self.c.execute("INSERT INTO busx_segments VALUES('202611','11','20262','甲','乙','candidate')")
        self.c.execute("INSERT INTO official_relations SELECT '11',payload FROM official_relations WHERE segment_id='10'")
        self.c.execute("INSERT INTO busx_route_stops SELECT '202611',position,station_id,source,source_order,status FROM busx_route_stops")
        self.detail["line"].update(lineId=other,name="21路")
        self.c.execute("INSERT INTO verified_routes VALUES(?,2,'pending_validation',?)",(other,json.dumps(self.detail)))
        self.c.commit()
        approve(self.c,other,"202611",True)
        approve_stop(self.c,other,"202611",1,A,"a",True)
        def getter(t):
            d=response()
            d["line"]["lineId"]=t["line_id"]
            d["buses"][0]["busId"]=t["line_id"]+"-bus"
            return d
        cache=ArrivalCache(getter,lambda:0,lambda:1000)
        targets=["202611,1",SEG+",1","202611,2"]
        items=dispatch(self.c,"/v1/arrivals/batch",{"target":targets},arrival_cache=cache)[1]["items"]
        self.assertEqual([r["arrivals"][0]["bus_id"] for r in items[:2]],[other+"-bus",SOURCE+"-bus"])
        self.assertEqual(items[2]["status"],"not_verified")

    def test_standalone_current_export_and_competing_revision(self):
        self.empty()
        self.c.execute("DELETE FROM verified_routes")
        self.c.commit()
        rev=dict(segment_id="10",revision="document-1",stops=[
            dict(position=1,station_id="101",station_name="甲"),
            dict(position=2,station_id="102",station_name="乙")])
        self.assertEqual(govern(self.c,True,{SEG:rev})["counts"],{"recover":1})
        self.assertEqual(self.row()["decision"],"confirmed")

    def test_rate_limit_shared_across_caches(self):
        from urllib.error import HTTPError
        from busx_live import LiveCache
        def limited(target):
            raise HTTPError("http://localhost",429,"limited",{"Retry-After":"120"},None)
        clock=[1]
        cache=ArrivalCache(limited,lambda:clock[0],lambda:1000)
        target=dict(line_id=SOURCE,target_order=1,station_id="a")
        self.assertEqual(cache.get_target(target)["status"],"unavailable")
        vehicles=LiveCache(lambda _:self.fail("rate limited"),lambda:clock[0])
        vehicles.backoff=cache.backoff
        clock[0]=120
        self.assertIsNone(vehicles.get("another",[("1","a")])["vehicles"])
        clock[0]=122
        self.assertFalse(cache.backoff.active())

    def test_simultaneous_requests_and_cache_bound(self):
        arrived=threading.Barrier(3)
        release=threading.Event()
        def getter(t):
            arrived.wait(timeout=3)
            release.wait(timeout=3)
            return response()
        cache=ArrivalCache(getter,lambda:0,lambda:1000)
        def target(i):
            return dict(line_id=SOURCE,target_order=1,station_id=str(i))
        threads=[threading.Thread(target=cache.get_target,args=(target(i),)) for i in range(2)]
        for t in threads: t.start()
        try:
            arrived.wait(timeout=3)
            for i in range(2,30):
                self.assertEqual(cache.get_target(target(i))["status"],"refresh_pending")
        finally:
            release.set()
            for t in threads: t.join(3)
        cache.getter=lambda t:response()
        for i in range(200): cache.get_target(target(i))
        self.assertEqual(len(cache.inflight),0)
        self.assertEqual(len(cache.entries),128)

    def test_wal_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"live"
            backup=db.with_name("backup")
            c=sqlite3.connect(db)
            self.addCleanup(c.close)
            self.c.backup(c)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("UPDATE busx_lines SET name='snapshot'")
            c.commit()
            transfer(db,backup)
            c.execute("DELETE FROM busx_lines")
            c.commit()
            transfer(backup,db,True)
            self.assertEqual(c.execute("SELECT name FROM busx_lines").fetchone()[0],"snapshot")
            with self.assertRaises(FileExistsError): transfer(db,backup)
