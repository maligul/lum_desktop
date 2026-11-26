"""v0.1.35: GUI catalogs answer from memory; a single-flight thread refreshes."""
from __future__ import annotations

import json
import threading
import time

import pytest

from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog


def _write(layout, run_id, period='2026-08', status='success', group='monthly_summary'):
    path = layout.run_manifest_path(run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'run_id': run_id, 'group': group, 'period': period,
                                'status': status, 'extracted_at': run_id}), encoding='utf-8')


@pytest.fixture
def layout(tmp_path):
    catalog_module.reset_manifest_cache()
    RunCatalog.reset_background_state()
    yield RootLayout(tmp_path / 'shared')
    RunCatalog.reset_background_state()


def _bg(layout):
    return RunCatalog(layout, cache_ttl=10.0, background=True)


def test_first_call_is_immediate_then_listener_delivers_runs(layout, monkeypatch):
    _write(layout, 'r-1')
    gate = threading.Event()
    original = RunCatalog._read_all_runs

    def gated(self):
        gate.wait(5)
        return original(self)
    monkeypatch.setattr(RunCatalog, '_read_all_runs', gated)
    calls = []
    catalog = _bg(layout)
    catalog.add_listener(lambda: calls.append(1))
    assert catalog.list_runs() == []          # no blocking on first use
    assert not catalog.snapshot_ready()
    gate.set()
    assert catalog.wait_until_idle(5)
    assert [r.run_id for r in catalog.list_runs()] == ['r-1']
    assert catalog.periods('monthly_summary') == ['2026-08']
    assert calls == [1]
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    assert calls == [1]                        # unchanged content: no notification


def test_memory_operations_never_touch_disk_on_caller_thread(layout, monkeypatch):
    _write(layout, 'r-1')
    catalog = _bg(layout)
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    io_threads = []
    for name in ('_read_all_runs', '_tombstone_ids', '_epoch'):
        original = getattr(RunCatalog, name)

        def recorder(self, *a, _original=original, **k):
            io_threads.append(threading.current_thread().name)
            return _original(self, *a, **k)
        monkeypatch.setattr(RunCatalog, name, recorder)
    me = threading.current_thread().name
    for other in (catalog, _bg(layout)):       # every GUI page has its own instance
        other.list_runs(group='monthly_summary', period='2026-08')
        other.periods('monthly_summary')
        other.cache_is_stale()
        other.refresh_if_stale()
    catalog.invalidate_cache()                 # marks stale, refresh off-thread
    assert catalog.wait_until_idle(5)
    assert io_threads and me not in io_threads


def test_single_flight_and_caller_never_waits_for_scan(layout, monkeypatch):
    _write(layout, 'r-1')
    catalog = _bg(layout)
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    scans = []
    original = RunCatalog._read_all_runs

    def slow(self):
        scans.append(1)
        time.sleep(0.4)
        return original(self)
    monkeypatch.setattr(RunCatalog, '_read_all_runs', slow)
    for _ in range(5):
        catalog.request_refresh()
    start = time.perf_counter()
    assert [r.run_id for r in catalog.list_runs()] == ['r-1']
    assert time.perf_counter() - start < 0.1
    assert catalog.wait_until_idle(5)
    assert 1 <= len(scans) <= 2                # one scan + at most one coalesced rerun


def test_invalidate_keeps_old_list_until_new_one_arrives(layout):
    _write(layout, 'r-1')
    catalog = _bg(layout)
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    _write(layout, 'r-2')
    RunCatalog(layout).invalidate_cache()      # e.g. trash.py / ETL finished
    assert {r.run_id for r in catalog.list_runs()} >= {'r-1'}
    assert catalog.wait_until_idle(5)
    assert {r.run_id for r in catalog.list_runs()} == {'r-1', 'r-2'}


def test_tombstoned_run_disappears_after_refresh(layout):
    _write(layout, 'r-1')
    _write(layout, 'r-2')
    catalog = _bg(layout)
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    tomb = layout.trash / '_tombstones'
    tomb.mkdir(parents=True)
    (tomb / 'r-1.json').write_text('{}', encoding='utf-8')
    catalog.invalidate_cache()
    assert catalog.wait_until_idle(5)
    assert [r.run_id for r in catalog.list_runs()] == ['r-2']


def test_refresh_error_keeps_previous_runs_and_reports(layout, monkeypatch):
    _write(layout, 'r-1')
    catalog = _bg(layout)
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    monkeypatch.setattr(RunCatalog, '_read_all_runs',
                        lambda self: (_ for _ in ()).throw(OSError('network gone')))
    catalog.request_refresh()
    assert catalog.wait_until_idle(5)
    assert [r.run_id for r in catalog.list_runs()] == ['r-1']
    assert 'network gone' in (catalog.last_error() or '')
