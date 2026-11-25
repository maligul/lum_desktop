"""Cross-process short critical section for shared-root lock metadata.

Keep the guard inode forever: deleting it while a waiter holds a descriptor
would allow two independent locks on two different filesystem objects.
"""
from __future__ import annotations

import os
import time
import threading
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Iterator

from lum_app.errors import DatasetLockedError


_thread_guards_lock = threading.Lock()
_thread_guards: dict[str, threading.RLock] = {}


@contextmanager
def guard_file(path: Path, *, timeout_seconds: float = 5.0) -> Iterator[None]:
    # POSIX fcntl record locks are process-wide: concurrent threads otherwise
    # enter the *same* OS guard. Serialize them separately within this process.
    key = str(path.absolute())
    with _thread_guards_lock:
        local_guard = _thread_guards.setdefault(key, threading.RLock())
    with local_guard:
        with _os_guard_file(path, timeout_seconds=timeout_seconds):
            yield


@contextmanager
def _os_guard_file(path: Path, *, timeout_seconds: float = 5.0) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b'0')
        deadline = time.monotonic() + timeout_seconds
        while not locked:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
                locked = True
            except (OSError, BlockingIOError) as exc:
                if time.monotonic() >= deadline:
                    raise DatasetLockedError(f'Kilit koruma dosyasina erisilemiyor: {path}') from exc
                time.sleep(0.05)
        yield
    finally:
        try:
            if locked:
                os.lseek(fd, 0, os.SEEK_SET)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.lockf(fd, fcntl.LOCK_UN, 1)
        finally:
            os.close(fd)
