import datetime as dt
import sqlite3
import tempfile
import unittest
from pathlib import Path

from event_store import seed, window
from collect_events import connect


class EventStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.legacy=self.root/"legacy"
        self.legacy.mkdir()
        self.a=self.legacy/"a.db"
        self.b=self.legacy/"b.db"
        self.dest=self.root/"managed"/"city_events.db"
        self.today=dt.date(2026,12,6)
        for path in (self.a,self.b):
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE events(id TEXT PRIMARY KEY,line_id TEXT,station TEXT,event_time TEXT,vehicle TEXT,direction TEXT,event_type TEXT)")
        self.add(self.a,"old","2026-11-29 08:00:00")
        self.add(self.a,"a","2026-11-30 08:00:00")
        self.add(self.a,"b","2026-12-04 08:00:00")
        self.add(self.b,"b","2026-12-04 08:00:00")
        self.add(self.b,"c","2026-12-06 08:00:00")
        self.add(self.b,"future","2026-12-07 00:00:00")

    def add(self,path,key,stamp,station="s"):
        with sqlite3.connect(path) as db:
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?)",(key,"1",station,stamp,"v","1","2"))

    def test_seven_days_and_idempotence(self):
        self.assertEqual(window(self.today),("2026-11-30","2026-12-07"))
        first=seed(self.dest,[self.a,self.b],self.today)
        second=seed(self.dest,[self.a,self.b],self.today)
        self.assertEqual(first,second)
        with sqlite3.connect(self.dest) as db:
            self.assertEqual(db.execute("SELECT id FROM events ORDER BY id").fetchall(),[("a",),("b",),("c",)])
        with sqlite3.connect(self.a) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],3)

    def test_conflicting_duplicate_rolls_back(self):
        with sqlite3.connect(self.b) as db:
            db.execute("UPDATE events SET station='different' WHERE id='b'")
        with self.assertRaisesRegex(ValueError,"conflicting payload"):
            seed(self.dest,[self.a,self.b],self.today)
        with sqlite3.connect(self.dest) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],0)

    def test_source_path_is_protected(self):
        with self.assertRaises(ValueError):seed(self.a,[self.a],self.today)
        with self.assertRaises(ValueError):seed(self.legacy/"new.db",[self.a],self.today)

    def test_existing_managed_events_preserved(self):
        self.dest.parent.mkdir()
        db=connect(self.dest)
        with db:
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?)",("new","1","s","2026-12-06 12:00:00","v","1","2"))
        db.close()
        seed(self.dest,[self.a,self.b],self.today)
        with sqlite3.connect(self.dest) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],4)


if __name__=="__main__":
    unittest.main()
