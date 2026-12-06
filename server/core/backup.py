"""Consistent SQLite backup to a new file, with integrity validation."""
import argparse
import os
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing

def backup(source,destination):
    source=Path(source).resolve();destination=Path(destination).resolve()
    if source==destination or destination.exists():raise ValueError("backup destination must be new")
    fd,tmp=tempfile.mkstemp(prefix=".backup-",dir=destination.parent);os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                raise ValueError("integrity check failed")
            if dst.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("foreign key check failed")
            dst.execute("PRAGMA journal_mode=DELETE")
        os.link(tmp,destination)
    finally:
        os.unlink(tmp)
    return destination
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path);p.add_argument("destination",type=Path)
    a=p.parse_args();print(backup(a.source,a.destination))
if __name__=="__main__":main()
