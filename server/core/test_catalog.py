import unittest
import tempfile
from pathlib import Path
from catalog import connect,bind_direction,publish_samples,read_reference,new_id

class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c=connect(Path(self.tmp.name)/"test.db")
        self.r=new_id();self.d=new_id();self.rev=new_id()
        self.c.execute("INSERT INTO routes VALUES(?,?)",(self.r,"D1001"))
        self.c.executemany("INSERT INTO directions VALUES(?,?,?,?)",[
            (self.d,self.r,"甲","乙"),(self.rev,self.r,"乙","甲")])
        bind_direction(self.c,"chelaile","001",self.d,{"source":"fixture"})
        bind_direction(self.c,"chelaile","002",self.rev,{"source":"fixture"})
    def tearDown(self):
        self.c.close();self.tmp.cleanup()
    def test_id_not_name(self):
        publish_samples(self.c,self.d,"2026-12-04",["08:10"],{"fixture":True})
        self.c.execute("UPDATE routes SET label='地铁专线D1001'")
        self.assertEqual(read_reference(self.c,"chelaile","001","2026-12-06")["departures"],["08:10"])
    def test_reverse_isolation(self):
        publish_samples(self.c,self.d,"2026-12-04",["08:10"],{"fixture":True})
        self.assertIsNone(read_reference(self.c,"chelaile","002","2026-12-06"))
    def test_mapping_conflict(self):
        with self.assertRaises(ValueError):bind_direction(self.c,"chelaile","001",self.rev,{"fixture":True})
    def test_bad_sample_no_overwrite(self):
        publish_samples(self.c,self.d,"2026-12-04",["08:10"],{"fixture":True})
        with self.assertRaises(ValueError):publish_samples(self.c,self.d,"2026-12-04",["25:10"],{"fixture":True})
        self.assertEqual(read_reference(self.c,"chelaile","001","2026-12-06")["departures"],["08:10"])
    def test_expiry(self):
        publish_samples(self.c,self.d,"2026-11-01",["08:10"],{"fixture":True})
        self.assertIsNone(read_reference(self.c,"chelaile","001","2026-12-06"))
    def test_prefer_day_type(self):
        publish_samples(self.c,self.d,"2026-12-04",["08:10"],{"fixture":True})
        publish_samples(self.c,self.d,"2026-11-29",["09:10"],{"fixture":True})
        self.assertEqual(read_reference(self.c,"chelaile","001","2026-12-06")["departures"],["09:10"])

if __name__=="__main__":unittest.main()
