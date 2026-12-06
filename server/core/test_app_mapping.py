import sqlite3
import json
import unittest
from app_mapping import review
from business_snapshot import SCHEMA

class MappingTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.l=sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.addCleanup(self.l.close)
        self.c.executescript(SCHEMA)
        self.c.executemany("INSERT INTO metadata VALUES(?,?)",[(k,json.dumps(v)) for k,v in
            {"status":"candidate_only","publication":"disabled","line_snapshot":"L","relation_snapshot":"R"}.items()])
        self.c.execute("INSERT INTO directions VALUES('d','10','10路','A','B','1','strict')")
        self.c.executemany("INSERT INTO stops VALUES(?,?,?,?,?)",[("d",1,"ea","pa","A"),("d",2,"eb","pb","B")])
        self.l.executescript("""
        CREATE TABLE busx_lines(id TEXT,official_id TEXT);
        CREATE TABLE busx_segments(id TEXT,line_id TEXT,start_name TEXT,end_name TEXT);
        CREATE TABLE busx_stations(id TEXT,official_id TEXT);
        CREATE TABLE busx_route_stops(segment_id TEXT,position INTEGER,station_id TEXT);
        INSERT INTO busx_lines VALUES('L10','10'),('L11','11');
        INSERT INTO busx_segments VALUES('s','L10','A','B'),('other','L11','A','B');
        INSERT INTO busx_stations VALUES('a','pa'),('b','pb'),('c','pc');
        INSERT INTO busx_route_stops VALUES('s',1,'a'),('s',2,'b'),('other',1,'a'),('other',2,'b');
        """)
    def test_unique_identity(self):
        r=review(self.c,self.l)
        self.assertEqual(r["counts"],{"unique_candidate":1})
        self.assertEqual(r["directions"][0]["matches"][0]["segment_id"],"s")
        self.assertEqual(r["matched_stop_occurrences"],2)
    def test_wrong_physical_identity(self):
        self.l.execute("UPDATE busx_route_stops SET station_id='c' WHERE segment_id='s' AND position=2")
        self.assertEqual(review(self.c,self.l)["counts"],{"sequence_or_endpoint_mismatch":1})
    def test_two_segments(self):
        self.l.execute("INSERT INTO busx_segments VALUES('s2','L10','A','B')")
        self.l.execute("INSERT INTO busx_route_stops SELECT 's2',position,station_id FROM busx_route_stops WHERE segment_id='s'")
        self.assertEqual(review(self.c,self.l)["counts"],{"ambiguous":1})
    def test_retired(self):
        self.l.executescript("CREATE TABLE busx_retired_segments(id TEXT); INSERT INTO busx_retired_segments VALUES('s');")
        self.assertEqual(review(self.c,self.l)["counts"],{"missing_parent":1})
    def test_competing(self):
        self.c.execute("INSERT INTO directions VALUES('d2','10','10路','A','B','2','strict')")
        self.c.execute("INSERT INTO stops SELECT 'd2',position,event_station_id,physical_source_id,label FROM stops WHERE direction_id='d'")
        self.assertEqual(review(self.c,self.l)["counts"],{"competing_direction":2})
if __name__=="__main__":unittest.main()
