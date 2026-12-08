import datetime as dt
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path
from remote_estimates import build,choose_day,ZONE
from app_http import handler


class RemoteEstimateTests(unittest.TestCase):
    def test_day_class_and_seven_day_window(self):
        target=dt.date(2026,12,8)
        days={"2026-12-06":[(100,200),(4000,5000)],
              "2026-12-07":[(100,200)],"2026-11-30":[(100,200),(4000,5000)]}
        self.assertEqual(choose_day(days,target)[1],"2026-12-07")

    def test_build_preserves_catalogue_and_never_invents_trips(self):
        with sqlite3.connect(":memory:") as c,sqlite3.connect(":memory:") as l:
            c.executescript("""
                CREATE TABLE journeys(id,direction_id,sample_date,departure_at);
                CREATE TABLE observations(journey_id,position,observed_at,event_type);
                INSERT INTO journeys VALUES('j','d','2026-12-07','2026-12-07T08:00:00');
                INSERT INTO observations VALUES('j',1,'2026-12-07T08:00:00','2'),('j',2,'2026-12-07T08:10:00','1');
                INSERT INTO journeys VALUES('bad','d','2026-12-07','2026-12-07T09:00:00');
                INSERT INTO observations VALUES('bad',1,'2026-12-07T09:00:00','2');
            """)
            l.executescript("""
                CREATE TABLE busx_lines(id,name);
                CREATE TABLE busx_segments(id,line_id,start_name,end_name);
                CREATE TABLE busx_stations(id,name,latitude,longitude);
                CREATE TABLE busx_route_stops(segment_id,position,station_id);
                INSERT INTO busx_lines VALUES('l','6路');
                INSERT INTO busx_segments VALUES('s','l','甲','乙'),('t','l','乙','甲');
                INSERT INTO busx_stations VALUES('a','甲',30.0,120.0),('b','乙',30.1,120.1);
                INSERT INTO busx_route_stops VALUES('s',1,'a'),('s',2,'b'),('t',1,'b'),('t',2,'a');
            """)
            result=build(c,l,{"s":("d",{1:"a",2:"b"}),"t":("d",{1:"a",2:"b"})},dt.date(2026,12,8),"run")
            self.assertFalse(result["is_realtime"])
            self.assertEqual(len(result["items"]),2)
            self.assertEqual(result["items"][0]["trips"],[(28800,29400)])
            self.assertEqual(result["items"][1]["trips"],[])

    def test_http_never_calls_live(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"daily.json"
            body={"schema":1,"service_date":"2026-12-08","is_realtime":False,
                  "source":"matched_historical_observations","bounds":{},"items":[]}
            raw=json.dumps(body,separators=(",",":")).encode()
            path.write_bytes(raw)
            def live(keys):raise AssertionError("must never call live")
            with ThreadingHTTPServer(("127.0.0.1",0),handler(None,live,
                clock=lambda:dt.datetime(2026,12,8,12,tzinfo=ZONE),estimate_file=path)) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    base="http://127.0.0.1:"+str(server.server_port)+"/v1/app/"
                    with urllib.request.urlopen(base+"estimates/daily") as response:
                        self.assertEqual(response.read(),raw)
                    with urllib.request.urlopen(base+"estimate-coverage") as response:
                        self.assertNotIn("items",json.load(response))
                    body["service_date"]="2026-12-07"
                    replacement=path.with_suffix(".new")
                    replacement.write_text(json.dumps(body));replacement.replace(path)
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        urllib.request.urlopen(base+"estimates/daily")
                    self.assertEqual(err.exception.code,404)
                finally:
                    server.shutdown();thread.join()


if __name__=="__main__":unittest.main()
