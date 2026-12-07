import sqlite3
import unittest
import json
from segment_bridge import bridge,audit
from business_snapshot import SCHEMA
from ingest import SCHEMA as STAGE

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.c,self.l,self.s=[sqlite3.connect(":memory:") for _ in range(3)]
        for db in (self.c,self.l,self.s):self.addCleanup(db.close)
        self.c.executescript(SCHEMA)
        self.c.executemany("INSERT INTO metadata VALUES(?,?)",[(k,json.dumps(v)) for k,v in {"status":"candidate_only","publication":"disabled","line_snapshot":"L","relation_snapshot":"R","start":"2026-12-01","end_exclusive":"2026-12-08"}.items()])
        self.c.execute("INSERT INTO directions VALUES('d','10','10路','A','B','1','strict')")
        self.c.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",[("d",1,"ea","pa","A"),("d",2,"eb","pb","B")])
        self.s.executescript(STAGE)
        self.s.executemany("INSERT INTO active_snapshots VALUES(?,?)",[("lines","L"),("relations","R")])
        self.s.executemany("INSERT INTO station_observations VALUES(?,?,?,?,?,?,?)",[("R","10","ea","A","seg","1","pa"),("R","10","eb","B","seg","2","pb")])
        self.l.executescript("""
        CREATE TABLE busx_lines(id TEXT,official_id TEXT);
        CREATE TABLE busx_segments(id TEXT,official_id TEXT,line_id TEXT,start_name TEXT,end_name TEXT);
        CREATE TABLE busx_stations(id TEXT,official_id TEXT);
        CREATE TABLE busx_route_stops(segment_id TEXT,position INTEGER,station_id TEXT);
        INSERT INTO busx_lines VALUES('L11','11');
        INSERT INTO busx_segments VALUES('2026seg','seg','L11','A','B');
        INSERT INTO busx_stations VALUES('a','pa'),('b','pb');
        INSERT INTO busx_route_stops VALUES('2026seg',1,'a'),('2026seg',2,'b');
        """)
    def run_bridge(self):return bridge(self.c,self.l,self.s)
    def test_cross_parent_and_audit(self):
        out=self.run_bridge()
        self.assertEqual(out["methods"],{"segment_identity":1})
        self.assertEqual(out["matched_stop_occurrences"],2)
        self.assertEqual(out["directions"][0]["official_segment_id"],"seg")
        self.assertEqual(out["directions"][0]["legacy_line_id"],"11")
        self.assertEqual(audit(self.c,out,"2026-12-07")["stops_with_samples"],0)
    def test_reverse_rejected(self):
        self.l.execute("UPDATE busx_segments SET start_name='B',end_name='A'")
        self.assertEqual(self.run_bridge()["counts"],{"reversed_endpoints":1})
    def test_sequence_mismatch(self):
        self.l.execute("UPDATE busx_route_stops SET station_id='a' WHERE position=2")
        self.assertEqual(self.run_bridge()["counts"],{"sequence_mismatch":1})
    def test_source_segment_ambiguity(self):
        self.s.execute("INSERT INTO station_observations SELECT digest,official_id,event_station_id,label,'other',position,physical_source_id FROM station_observations")
        self.assertEqual(self.run_bridge()["counts"],{"source_segment_ambiguous":1})
    def test_collision_with_baseline(self):
        self.c.execute("INSERT INTO directions VALUES('d2','11','11路','A','B','1','strict')")
        self.c.execute("INSERT INTO stops SELECT 'd2',position,event_station_id,physical_source_id,label FROM stops WHERE direction_id='d'")
        self.assertEqual(self.run_bridge()["counts"],{"competing_direction":2})
    def test_wrong_snapshot(self):
        self.s.execute("UPDATE active_snapshots SET digest='X' WHERE kind='relations'")
        with self.assertRaises(ValueError):self.run_bridge()
if __name__=="__main__":unittest.main()
