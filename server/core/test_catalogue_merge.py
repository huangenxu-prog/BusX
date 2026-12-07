import json
import sqlite3
import unittest
from catalogue_merge import apply_repairs

SCHEMA="""
CREATE TABLE busx_lines(id TEXT PRIMARY KEY,official_id TEXT,name TEXT);
CREATE TABLE busx_segments(id TEXT PRIMARY KEY,official_id TEXT UNIQUE,line_id TEXT,start_name TEXT,end_name TEXT,status TEXT,payload TEXT);
CREATE TABLE busx_stations(id TEXT PRIMARY KEY,official_id TEXT);
CREATE TABLE busx_route_stops(segment_id TEXT,position INTEGER,station_id TEXT,source_order TEXT,source TEXT,status TEXT,PRIMARY KEY(segment_id,position));
CREATE TABLE busx_source_mapping(entity_type TEXT,busx_id TEXT,status TEXT);
CREATE TABLE official_lines(segment_id TEXT,payload TEXT);
INSERT INTO busx_lines VALUES('L','10','10路');
INSERT INTO busx_stations VALUES('a','pa'),('b','pb');
"""
RAW=json.dumps({"id":"seg","line_id":"10","line_name":"10路","line_up":"A-B","line_down":"B-A"})
SID="2026seg"
M={"directions":[{"direction_id":"d","status":"unique_candidate","matches":[{"segment_id":SID,"positions":[{"position":1,"station_id":"a","official_station_id":"pa"},{"position":2,"station_id":"b","official_station_id":"pb"}]}]}]}
class MergeTests(unittest.TestCase):
    def setUp(self):
        self.src,self.dst=[sqlite3.connect(":memory:") for _ in range(2)]
        for db in (self.src,self.dst):
            self.addCleanup(db.close);db.executescript(SCHEMA)
            db.execute("INSERT INTO official_lines VALUES('seg',?)",(RAW,))
        self.src.execute("INSERT INTO busx_segments VALUES(?,'seg','L','A','B','static_candidate',?)",(SID,RAW))
        self.src.executemany("INSERT INTO busx_route_stops VALUES(?,?,?,?,'official','static_candidate')",[(SID,1,"a","1"),(SID,2,"b","2")])
    def old(self):
        self.dst.execute("INSERT INTO busx_segments VALUES(?,'seg','L','B','A','candidate',?)",(SID,RAW))
    def run_merge(self):return apply_repairs(self.dst,self.src,M)
    def test_reversed_empty_and_idempotent(self):
        self.old()
        changes,skipped=self.run_merge()
        self.assertEqual(changes[0]["action"],"fill_sequence")
        self.assertEqual(self.dst.execute("SELECT start_name,end_name FROM busx_segments").fetchone(),("A","B"))
        self.assertEqual(self.run_merge(),([],{"already_present":1}))
    def test_verified_protected(self):
        self.old()
        self.dst.execute("INSERT INTO busx_source_mapping VALUES('segment',?,'verified')",(SID,))
        self.assertEqual(self.run_merge(),([],{"verified_live_mapping":1}))
        self.assertEqual(self.dst.execute("SELECT count(*) FROM busx_route_stops").fetchone()[0],0)
    def test_nonempty_protected(self):
        self.old()
        self.dst.execute("INSERT INTO busx_route_stops VALUES(?,1,'b','1','official','static_candidate')",(SID,))
        self.assertEqual(self.run_merge(),([],{"populated_sequence_protected":1}))
    def test_insert_with_original_payload(self):
        self.assertEqual(self.run_merge()[0][0]["action"],"insert_segment")
    def test_missing_raw_payload(self):
        self.dst.execute("DELETE FROM official_lines")
        self.assertEqual(self.run_merge(),([],{"new_segment_evidence_missing":1}))
    def test_station_change(self):
        self.old();self.dst.execute("UPDATE busx_stations SET official_id='different' WHERE id='b'")
        self.assertEqual(self.run_merge(),([],{"station_identity_changed":1}))
    def test_official_revision_protected(self):
        self.old()
        self.dst.execute("CREATE TABLE busx_official_current(segment_id TEXT)")
        self.dst.execute("INSERT INTO busx_official_current VALUES(?)",(SID,))
        self.assertEqual(self.run_merge(),([],{"official_revision":1}))
if __name__=="__main__":unittest.main()
