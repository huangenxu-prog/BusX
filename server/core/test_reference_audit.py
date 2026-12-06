import unittest
import json
import test_app_mapping
from reference_audit import audit
from yesterday_reference import reference

class ReferenceTests(unittest.TestCase):
    def setUp(self):
        f=test_app_mapping.MappingTests("test_unique_identity");f.setUp()
        self.addCleanup(f.doCleanups);self.c=f.c;self.l=f.l
        self.c.executemany("INSERT INTO metadata VALUES(?,?)",[(k,json.dumps(v)) for k,v in {"start":"2026-11-30","end_exclusive":"2026-12-07"}.items()])
        self.c.execute("INSERT INTO journeys VALUES('j','d','2026-12-05','2026-12-05T09:00:00')")
        self.c.executemany("INSERT INTO observations VALUES(?,?,?,?)",[("j",1,"2026-12-05T09:00:00","2"),("j",2,"2026-12-05T09:20:00","1")])

    def test_mapped_coverage(self):
        r=audit(self.c,self.l,"2026-12-06")
        self.assertEqual((r["mapped_directions"],r["directions_with_samples"],r["stops_with_samples"],r["sample_count"]),(1,1,2,2))
        self.assertEqual(r["non_origin_stops_with_samples"],1)
        self.assertEqual(audit(self.c,self.l,"2026-12-07")["sample_count"],0)

    def test_unmapped_excluded(self):
        self.l.execute("UPDATE busx_route_stops SET station_id='c' WHERE segment_id='s' AND position=2")
        self.assertEqual(audit(self.c,self.l,"2026-12-06")["mapped_directions"],0)

    def test_wrong_event_type_rejected(self):
        self.c.execute("UPDATE observations SET event_type='2' WHERE position=2")
        with self.assertRaises(ValueError):reference(self.c,"d",2,"2026-12-06")

if __name__=="__main__":unittest.main()
