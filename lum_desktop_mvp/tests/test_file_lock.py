import os
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from lum_app.atomic import FileLock, atomic_write_json
from lum_app.errors import DatasetLockedError


def test_orphaned_same_host_lock_is_recovered_immediately(tmp_path: Path) -> None:
    path = tmp_path / "period.lock"
    atomic_write_json(
        path,
        {
            "pid": 2_000_000_000,
            "host": socket.gethostname(),
            "created_at": datetime.now(UTC).isoformat(),
        },
    )

    with FileLock(path, timedelta(hours=12)):
        assert path.exists()

    assert not path.exists()
    assert len(list(tmp_path.glob("period.lock.orphaned.*"))) == 1


def test_live_same_host_lock_remains_protected(tmp_path: Path) -> None:
    path = tmp_path / "period.lock"
    atomic_write_json(
        path,
        {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "created_at": datetime.now(UTC).isoformat(),
        },
    )

    with pytest.raises(DatasetLockedError), FileLock(path, timedelta(hours=12)):
        pass


def test_live_13_hour_owner_not_reclaimed(tmp_path: Path) -> None:
    path = tmp_path / 'period.lock'
    payload = {
        'pid': os.getpid(), 'host': socket.gethostname(),
        'created_at': (datetime.now(UTC) - timedelta(hours=13)).isoformat(),
        'owner_id': 'live-owner',
    }
    atomic_write_json(path, payload)
    old_bytes = path.read_bytes()
    with pytest.raises(DatasetLockedError):
        with FileLock(path, timedelta(hours=12)):
            pass
    assert path.read_bytes() == old_bytes


def test_remote_or_malformed_lock_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / 'period.lock'
    for body in ({'host': 'another-machine', 'pid': 12345, 'created_at': '2000-01-01T00:00:00+00:00'}, None):
        if body is None:
            path.write_text('{ broken', encoding='utf-8')
        else:
            atomic_write_json(path, body)
        original = path.read_bytes()
        with pytest.raises(DatasetLockedError):
            with FileLock(path, timedelta(hours=12)):
                pass
        assert path.read_bytes() == original


def test_stale_owner_cannot_unlink_new_owner(tmp_path: Path) -> None:
    path = tmp_path / 'period.lock'
    lock = FileLock(path, timedelta(hours=12))
    lock.__enter__()
    try:
        replacement = {'owner_id': 'replacement', 'pid': os.getpid(),
                       'host': socket.gethostname(), 'created_at': datetime.now(UTC).isoformat()}
        atomic_write_json(path, replacement)
        lock.__exit__(None, None, None)
        assert path.is_file()
        assert path.read_text(encoding='utf-8').find('replacement') >= 0
    finally:
        path.unlink(missing_ok=True)


def _competing_lock_worker(path: str, ready, results):
    from lum_app.atomic import FileLock
    from lum_app.errors import DatasetLockedError
    try:
        with FileLock(Path(path), timedelta(hours=12)):
            results.put('acquired')
            ready.wait(3)
    except DatasetLockedError:
        results.put('blocked')


def test_two_processes_only_one_acquires(tmp_path: Path) -> None:
    from multiprocessing import get_context
    ctx = get_context('spawn')
    ready = ctx.Event()
    results = ctx.Queue()
    path = str(tmp_path / 'parallel.lock')
    first = ctx.Process(target=_competing_lock_worker, args=(path, ready, results))
    first.start()
    assert results.get(timeout=5) == 'acquired'
    second = ctx.Process(target=_competing_lock_worker, args=(path, ready, results))
    second.start()
    try:
        assert results.get(timeout=5) == 'blocked'
    finally:
        ready.set()
        first.join(5)
        second.join(5)
        if first.is_alive(): first.terminate(); first.join()
        if second.is_alive(): second.terminate(); second.join()


def test_guard_always_closes_descriptor_when_unlock_raises(tmp_path, monkeypatch):
    """An OS/SMB unlock failure must not leak the guard descriptor."""
    fcntl = pytest.importorskip("fcntl")
    from lum_app.lock_guard import guard_file
    import lum_app.lock_guard as module

    original_lockf = fcntl.lockf
    original_close = module.os.close
    observed_closes = []

    def flaky_lockf(fd, operation, length=0, *args):
        if operation == fcntl.LOCK_UN:
            raise OSError('simulated unlock error')
        return original_lockf(fd, operation, length, *args)

    def tracking_close(fd):
        observed_closes.append(fd)
        return original_close(fd)

    monkeypatch.setattr(fcntl, 'lockf', flaky_lockf)
    monkeypatch.setattr(module.os, 'close', tracking_close)
    with pytest.raises(OSError, match='simulated unlock error'):
        with guard_file(tmp_path / 'guard'):
            pass
    assert len(observed_closes) == 1
