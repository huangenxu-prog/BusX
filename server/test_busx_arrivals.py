import json
import sqlite3
import unittest
from busx_arrivals import parse_arrivals, ArrivalCache, resolve_target
from busx_approve import approve
from busx_approve_stop import approve_stop
from busx_api import dispatch

SOURCE="test-source"
SEG="202610"
A="2026101"
B="2026102"

def fixture():
    c=sqlite3.connect(":memory:")
    c.row_factory=sqlite3.Row
    c.executescript("""
    CREATE TABLE busx_lines(id TEXT PRIMARY KEY,name TEXT);
    CREATE TABLE busx_segments(id TEXT PRIMARY KEY,official_id TEXT,line_id TEXT);
    CREATE TABLE busx_stations(official_id TEXT,id TEXT,name TEXT,latitude REAL,longitude REAL);
    CREATE TABLE official_relations(segment_id TEXT,payload TEXT);
    CREATE TABLE verified_routes(realtime_line_id TEXT PRIMARY KEY,station_count INTEGER,status TEXT,payload TEXT);
    CREATE TABLE busx_route_stops(segment_id TEXT,position INTEGER,station_id TEXT);
    CREATE TABLE busx_source_mapping(entity_type TEXT,busx_id TEXT,source TEXT,source_id TEXT,status TEXT,payload TEXT,
        PRIMARY KEY(entity_type,busx_id,source,source_id));
    INSERT INTO busx_lines VALUES('20261','D1001');
    INSERT INTO busx_segments VALUES('202610','10','20261');
    INSERT INTO busx_stations VALUES('101','2026101','甲',29.9,120.6),('102','2026102','乙',29.91,120.6);
    INSERT INTO busx_route_stops VALUES('202610',1,'2026101'),('202610',2,'2026102');
    """)
    for i,oid,name in [(1,"101","甲"),(2,"102","乙")]:
        c.execute("INSERT INTO official_relations VALUES(?,?)",("10",json.dumps({"station_number":i,"station_id":oid,"station_name":name})))
    data={"line":{"lineId":SOURCE,"name":"地铁专线D1001","stationsNum":2,"startSn":"甲","endSn":"乙"},
          "stations":[{"order":1,"sId":"a","physicalStId":"physical-a","sn":"甲","wgsLat":29.9,"wgsLng":120.6},
                      {"order":2,"sId":"b","physicalStId":"physical-b","sn":"乙","wgsLat":29.92,"wgsLng":120.6}]}
    c.execute("INSERT INTO verified_routes VALUES(?,2,'pending_validation',?)",(SOURCE,json.dumps(data)))
    c.commit()
    return c

def response(now=1000):
    return {"line":{"lineId":SOURCE},"targetOrder":1,"realData":True,
            "buses":[{"busId":"test","eta":{"arrivalTime":(now+30)*1000,"travelTime":30}},
                     {"busId":"other","eta":None}]}

class ArrivalTests(unittest.TestCase):
    def setUp(self):
        self.c=fixture()
    def tearDown(self):
        self.c.close()
    def enable(self):
        approve(self.c,SOURCE,SEG,True)
        approve_stop(self.c,SOURCE,SEG,1,A,"a",True)
    def test_preview_no_write(self):
        r=approve(self.c,SOURCE,SEG)
        self.assertEqual(r["coordinate_candidates"],1)
        self.assertEqual(len(r["coordinate_review"]),1)
        self.assertIsNone(resolve_target(self.c,SEG,1))
    def test_route_only_blocks_arrivals(self):
        approve(self.c,SOURCE,SEG,True)
        self.assertIsNone(resolve_target(self.c,SEG,1))
    def test_stop_review_and_coordinate_isolation(self):
        self.enable()
        self.assertEqual(resolve_target(self.c,SEG,1)["station_id"],"a")
        with self.assertRaises(ValueError):
            approve_stop(self.c,SOURCE,SEG,2,B,"b",True)
        self.assertIsNone(resolve_target(self.c,SEG,2))
    def test_wrong_target_rejected(self):
        self.enable()
        d=response()
        d["targetOrder"]=2
        with self.assertRaises(ValueError):
            parse_arrivals(resolve_target(self.c,SEG,1),d,1000)
    def test_missing_and_expired_eta(self):
        self.enable()
        target=resolve_target(self.c,SEG,1)
        self.assertEqual(len(parse_arrivals(target,response(),1000)["arrivals"]),1)
        self.assertEqual(parse_arrivals(target,response(),1040)["status"],"no_prediction")
    def test_cache_and_endpoint(self):
        self.enable()
        calls=[]
        def get(target):
            calls.append(target)
            return response()
        cache=ArrivalCache(get,lambda:0,lambda:1000)
        path="/v1/segments/"+SEG+"/arrivals"
        self.assertEqual(dispatch(self.c,path,{"position":["1"]})[1]["status"],"not_verified")
        for _ in range(2):
            self.assertEqual(dispatch(self.c,path,{"position":["1"]},arrival_cache=cache)[1]["status"],"predicted")
        self.assertEqual(len(calls),1)
    def test_source_unavailable(self):
        self.enable()
        d=response()
        d["realData"]=False
        self.assertIsNone(parse_arrivals(resolve_target(self.c,SEG,1),d,1000)["arrivals"])
    def test_conflicting_stop(self):
        approve(self.c,SOURCE,SEG,True)
        self.c.execute("INSERT INTO busx_source_mapping VALUES('station_physical','other','chelaile','physical-a','verified',NULL)")
        self.c.commit()
        with self.assertRaises(ValueError):
            approve_stop(self.c,SOURCE,SEG,1,A,"a",True)

if __name__=="__main__":
    unittest.main()
