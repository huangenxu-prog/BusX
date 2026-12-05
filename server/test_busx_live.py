import sqlite3
import unittest
import json
from busx_live import LiveCache
from busx_api import dispatch

SOURCE="0575169646716"
EXPECTED=[("1","a"),("2","b")]
SID="202617301149"

def detail(buses=None):
    return {"line":{"lineId":SOURCE},"stations":[{"order":1,"sId":"a"},{"order":2,"sId":"b"}],
            "buses": [{"busId":"test","order":1,"lat":29.9,"lng":120.6}] if buses is None else buses}

class CacheTests(unittest.TestCase):
    def setUp(self):
        self.t=0
        self.calls=0
        self.data=detail()
        self.fail=False
        self.cache=LiveCache(self.getter,lambda:self.t,lambda:1000+self.t)
    def getter(self,sid):
        self.calls+=1
        if self.fail: raise TimeoutError()
        return self.data
    def test_cache_hit(self):
        self.assertEqual(self.cache.get(SOURCE,EXPECTED)["status"],"fresh")
        self.t=5
        self.assertEqual(self.cache.get(SOURCE,EXPECTED)["status"],"fresh")
        self.assertEqual(self.calls,1)
    def test_timeout_and_expiry(self):
        self.cache.get(SOURCE,EXPECTED)
        self.t=16
        self.fail=True
        result=self.cache.get(SOURCE,EXPECTED)
        self.assertEqual(result["status"],"stale")
        self.assertEqual(len(result["vehicles"]),1)
        self.assertIsNone(result["arrivals"])
        self.t=61
        self.assertIsNone(self.cache.get(SOURCE,EXPECTED)["vehicles"])
        self.t=72
        self.fail=False
        self.assertEqual(self.cache.get(SOURCE,EXPECTED)["status"],"fresh")
    def test_valid_empty(self):
        self.cache.get(SOURCE,EXPECTED)
        self.t=16
        self.data=detail([])
        r=self.cache.get(SOURCE,EXPECTED)
        self.assertEqual(r["status"],"empty")
        self.assertEqual(r["vehicles"],[])
    def test_changed_direction(self):
        self.data["stations"][0]["sId"]="wrong"
        self.assertEqual(self.cache.get(SOURCE,EXPECTED)["status"],"unavailable")
    def test_unverified(self):
        self.assertEqual(self.cache.get(SOURCE,[])["status"],"not_verified")
        self.assertEqual(self.calls,0)

class MappingTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.c.row_factory=sqlite3.Row
        self.c.executescript("""
          CREATE TABLE busx_segments(id TEXT PRIMARY KEY);
          CREATE TABLE busx_source_mapping(entity_type TEXT,busx_id TEXT,source TEXT,source_id TEXT,status TEXT,payload TEXT);
          CREATE TABLE verified_routes(realtime_line_id TEXT PRIMARY KEY,station_count INTEGER,status TEXT,payload TEXT);
        """)
        self.c.execute("INSERT INTO busx_segments VALUES(?)",(SID,))
        self.c.execute("INSERT INTO busx_source_mapping VALUES('segment',?,'chelaile',?,'candidate',NULL)",(SID,SOURCE))
        self.c.execute("INSERT INTO verified_routes VALUES(?,2,'verified',?)",(SOURCE,json.dumps(detail())))
        self.calls=0
        def getter(sid):
            self.calls+=1
            return detail()
        self.cache=LiveCache(getter)
    def tearDown(self):
        self.c.close()
    def request(self,cache):
        return dispatch(self.c,"/v1/segments/"+SID+"/live",{},cache)[1]
    def test_candidates_are_not_live(self):
        self.assertEqual(self.request(self.cache)["status"],"not_verified")
        self.assertEqual(self.calls,0)
    def test_opt_in_and_verified(self):
        self.c.execute("UPDATE busx_source_mapping SET status='verified'")
        self.assertEqual(self.request(None)["status"],"not_verified")
        self.assertEqual(self.request(self.cache)["status"],"fresh")
        self.assertEqual(self.calls,1)
    def test_ambiguous_mapping(self):
        self.c.execute("UPDATE busx_source_mapping SET status='verified'")
        self.c.execute("INSERT INTO busx_source_mapping VALUES('segment','other','chelaile',?,'verified',NULL)",(SOURCE,))
        self.assertEqual(self.request(self.cache)["status"],"not_verified")
        self.assertEqual(self.calls,0)

if __name__=="__main__":
    unittest.main()
