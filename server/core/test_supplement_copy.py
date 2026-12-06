import unittest
import sqlite3
import test_app_mapping
from supplement_copy import apply_copy

class CopyTests(unittest.TestCase):
    def setUp(self):
        f=test_app_mapping.MappingTests("test_unique_identity");f.setUp()
        self.addCleanup(f.doCleanups)
        self.c=f.c;self.l=f.l
        self.l.execute("DELETE FROM busx_route_stops WHERE segment_id='s'")
        # Production-like required provenance fields, deliberately without defaults.
        self.l.executescript("""
            ALTER TABLE busx_route_stops RENAME TO old_route_stops;
            CREATE TABLE busx_route_stops(
                segment_id TEXT NOT NULL, position INTEGER NOT NULL, station_id TEXT NOT NULL,
                source TEXT NOT NULL, source_order TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY(segment_id,position));
            INSERT INTO busx_route_stops SELECT segment_id,position,station_id,
                'official',CAST(position AS TEXT),'static_candidate' FROM old_route_stops;
            DROP TABLE old_route_stops;
        """)
        self.l.commit()

    def test_apply_and_idempotence(self):
        r=apply_copy(self.c,self.l)
        self.assertEqual(r["added_directions"],1)
        self.assertEqual(r["added_stop_occurrences"],2)
        self.assertEqual(r["after"],{"unique_candidate":1})
        self.assertEqual(self.l.execute("SELECT source,source_order,status FROM busx_route_stops WHERE segment_id=\'s\' ORDER BY position").fetchall(),[("official","1","static_candidate"),("official","2","static_candidate")])
        self.assertEqual(apply_copy(self.c,self.l)["added_directions"],0)

    def test_constraint_rolls_back(self):
        self.l.executescript("""CREATE TRIGGER reject_second BEFORE INSERT ON busx_route_stops
          WHEN NEW.position=2 BEGIN SELECT RAISE(ABORT,'test'); END;""")
        with self.assertRaises(sqlite3.IntegrityError):apply_copy(self.c,self.l)
        self.assertEqual(self.l.execute("SELECT count(*) FROM busx_route_stops WHERE segment_id='s'").fetchone()[0],0)

    def test_competing_not_applied(self):
        self.c.execute("INSERT INTO directions VALUES('d2','10','10路','A','B','2','strict')")
        self.c.execute("INSERT INTO stops SELECT 'd2',position,event_station_id,physical_source_id,label FROM stops WHERE direction_id='d'")
        self.assertEqual(apply_copy(self.c,self.l)["added_directions"],0)

if __name__=="__main__":unittest.main()
