"""Serialize BusX maintenance CLIs with the release script on local Linux."""
import fcntl
import os
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def writer_lock(database):
    path = Path(database).resolve().parent / ".busx-maintenance.lock"
    # The deploy script owns descriptor 9 across its database subprocesses.
    try:
        inherited = os.path.samestat(os.fstat(9), path.stat())
    except OSError:
        inherited = False
    if inherited:
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
        return
    try:
        handle = path.open("rb")
    except FileNotFoundError:
        handle = path.open("ab")
    with handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("BusX maintenance already running") from exc
        yield
