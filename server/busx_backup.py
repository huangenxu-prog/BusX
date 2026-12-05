"""SQLite online backup, including committed WAL pages. Destination must be new."""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path


def verify(c):
    if c.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("database integrity failure")
    if c.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("foreign key failure")


def transfer(source, destination, restore=False):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise ValueError("source equals destination")
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as src:
        verify(src)
        if restore:
            if not destination.is_file():
                raise ValueError("active database missing")
        else:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        try:
            with closing(sqlite3.connect(destination.as_uri()+"?mode=rw", uri=True)) as dst:
                src.backup(dst)
                verify(dst)
        except BaseException:
            if not restore:
                destination.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source")
    p.add_argument("destination")
    p.add_argument("--restore", action="store_true")
    a = p.parse_args()
    transfer(a.source, a.destination, a.restore)
