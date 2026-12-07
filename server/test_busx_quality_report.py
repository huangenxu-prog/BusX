import sqlite3
import unittest
from busx_quality_report import catalogue_audit
class QualityTests(unittest.TestCase):
    def test_missing_and_duplicate_not_excluded_from_denominator(self):
        with sqlite3.connect(':memory:') as c:
            c.executescript("""
            CREATE TABLE busx_lines(id TEXT,official_id TEXT,name TEXT);
            CREATE TABLE busx_segments(id TEXT,official_id TEXT,line_id TEXT);
            CREATE TABLE official_lines(segment_id TEXT);
            CREATE TABLE busx_stations(id TEXT,official_id TEXT);
            CREATE TABLE busx_route_stops(segment_id TEXT,position INT,station_id TEXT);
            CREATE TABLE busx_retired_segments(id TEXT);
            INSERT INTO busx_lines VALUES('l','01','60');
            INSERT INTO busx_segments VALUES('a','1','l'),('b','2','l'),('c','2','l'),('d','4','l');
            INSERT INTO official_lines VALUES('1'),('2'),('3'),('4');
            INSERT INTO busx_retired_segments VALUES('d');
            INSERT INTO busx_stations VALUES('s1','01'),('s2','02');
            INSERT INTO busx_route_stops VALUES('a',1,'s1'),('a',2,'s2'),('b',1,'s1'),('b',2,'s2');
            """)
            g={'segments':[{'segment_id':'a','decision':'confirmed','source_ids':['x']},
                           {'segment_id':'b','decision':'confirmed','source_ids':['y']}]}
            result=catalogue_audit(c,g)
            self.assertEqual(result['known_direction_count'],3)
            self.assertEqual(result['official_segment_presence']['numerator'],1)
            self.assertEqual(result['confirmed_complete_directions']['numerator'],1)
            self.assertEqual(result['missing_official_segment_ids'],['3'])
            self.assertEqual(result['duplicate_official_segment_ids'],{'2':['b','c']})
            self.assertFalse(result['final_acceptance'])
