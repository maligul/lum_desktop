import json
import os
import socket
from pathlib import Path

import pytest

from lum_app.paths import RootLayout
from lum_app.storage.run_use import has_live_read_leases, run_read_lease
from lum_app.storage.trash_inventory import TrashSafetyError


def _make_run(layout, name='r-example'):
    path = layout.run_manifest_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{}', encoding='utf-8')
    return name


def test_active_read_lease_blocks_delete(tmp_path):
    layout = RootLayout(tmp_path)
    run_id = _make_run(layout)
    assert not has_live_read_leases(layout, run_id)
    with run_read_lease(layout, (run_id,)):
        assert has_live_read_leases(layout, run_id)
    assert not has_live_read_leases(layout, run_id)


def test_reader_started_after_tombstone_fails(tmp_path):
    layout = RootLayout(tmp_path)
    run_id = _make_run(layout)
    tombstone = layout.trash / '_tombstones' / (run_id + '.json')
    tombstone.parent.mkdir(parents=True, exist_ok=True)
    tombstone.write_text('{}')
    with pytest.raises(TrashSafetyError):
        with run_read_lease(layout, (run_id,)):
            pass
    assert not has_live_read_leases(layout, run_id)


def test_remote_or_malformed_lease_fails_closed(tmp_path):
    layout = RootLayout(tmp_path)
    run_id = _make_run(layout)
    folder = layout.run_leases / run_id
    folder.mkdir(parents=True)
    (folder / 'other.json').write_text(json.dumps({'host': 'another-host', 'pid': 999999999, 'token': 'different'}))
    assert has_live_read_leases(layout, run_id)
    (folder / 'other.json').unlink()
    (folder / 'other.json').write_text('{bad json')
    assert has_live_read_leases(layout, run_id)


def test_reader_crash_local_dead_lease_recoverable(tmp_path, monkeypatch):
    layout = RootLayout(tmp_path)
    run_id = _make_run(layout)
    folder = layout.run_leases / run_id
    folder.mkdir(parents=True)
    (folder / 'dead.json').write_text(json.dumps({'host': socket.gethostname(), 'pid': 999999999, 'token': 'dead'}))
    from lum_app.atomic import FileLock
    monkeypatch.setattr(FileLock, '_local_process_alive', staticmethod(lambda pid: False))
    assert not has_live_read_leases(layout, run_id)
    assert not (folder / 'dead.json').exists()


def test_exception_releases_own_read_lease(tmp_path):
    layout = RootLayout(tmp_path)
    run_id = _make_run(layout)
    with pytest.raises(RuntimeError):
        with run_read_lease(layout, (run_id,)):
            raise RuntimeError('query failed')
    assert not has_live_read_leases(layout, run_id)


def test_multiple_run_acquisition_is_atomic_when_one_tombstoned(tmp_path):
    layout = RootLayout(tmp_path)
    a = _make_run(layout, 'r-a')
    b = _make_run(layout, 'r-b')
    marker = layout.trash / '_tombstones' / 'r-b.json'
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{}')
    with pytest.raises(TrashSafetyError):
        with run_read_lease(layout, (a, b)):
            pass
    assert not has_live_read_leases(layout, a)
