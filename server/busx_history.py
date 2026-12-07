"""Opt-in, bounded asynchronous archive of verified upstream observations.
Prediction is not an observed arrival. No network calls, catalogue writes or auto-purge.
"""
import hashlib
import json
import logging
import queue
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

LOG=logging.getLogger("busx.history")
SCHEMA="""
CREATE TABLE IF NOT EXISTS upstream_snapshots(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('prediction','position')),
 source TEXT NOT NULL CHECK(source='chelaile'), source_line TEXT NOT NULL,
 observed_epoch INTEGER NOT NULL, identity TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS upstream_line_time ON upstream_snapshots(kind,source_line,observed_epoch);
"""
def canonical(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def connect(path):
    c=sqlite3.connect(path,timeout=3)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.executescript(SCHEMA)
        return c
    except BaseException:
        c.close()
        raise

class HistoryArchive:
    def __init__(self,path,capacity=512):
        self.path=Path(path).resolve()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.queue=queue.Queue(maxsize=capacity)
        self.thread=threading.Thread(target=self._run,name="busx-history",daemon=True)
        self.thread.start()

    def submit(self,kind,source_line,observed_epoch,identity,payload):
        # Only validated normalized snapshots are supplied by the cache adapters.
        # No DB access on request threads; the queue is bounded.
        try:
            if kind not in ("prediction","position"):raise ValueError("unknown snapshot kind")
            i=canonical(identity);p=canonical(payload)
            if len(i)+len(p)>1_000_000:raise ValueError("snapshot too large")
            epoch=int(observed_epoch)
            row=(hashlib.sha256(canonical([kind,source_line,epoch,i,p]).encode()).hexdigest(),
                 kind,"chelaile",source_line,epoch,i,p)
            self.queue.put_nowait(row)
        except (ValueError,TypeError,OverflowError,queue.Full):
            LOG.warning("history snapshot dropped: invalid or queue full")

    def _run(self):
        while True:
            first=self.queue.get()
            batch=[first]
            for _ in range(63):
                try:batch.append(self.queue.get_nowait())
                except queue.Empty:break
            try:
                with closing(connect(self.path)) as c, c:
                    c.executemany("INSERT OR IGNORE INTO upstream_snapshots VALUES(?,?,?,?,?,?,?)",batch)
            except (OSError,sqlite3.Error):
                # Failure is observable but must not disable live responses.
                LOG.exception("history write failed; %d snapshots not persisted",len(batch))
            finally:
                for _ in batch:self.queue.task_done()

def record(archive,kind,source_line,stamp,identity,payload):
    if archive is None:return
    try:archive.submit(kind,source_line,stamp,identity,payload)
    except Exception:
        LOG.exception("history submission failed")
