"""v0.1.35: manifest scans reuse unchanged files (one listing instead of N opens)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog


def _write(layout: RootLayout, run_id: str, *, status='success', period='2026-08',
           group='monthly_summary', bump: int = 0) -> Path:
    path = layout.run_manifest_path(run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'run_id': run_id, 'group': group, 'period': period,
                                'status': status, 'extracted_at': f'2026-08-01T00:00:0{bump}'}),
                    encoding='utf-8')
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + bump * 1_000_000_000))
    return path


@pytest.fixture
def reads(monkeypatch):
    calls: list[str] = []
    original = catalog_module.read_json

    def counting(path):
        calls.append(Path(path).name)
        return original(path)
    monkeypatch.setattr(catalog_module, 'read_json', counting)
    return calls


@pytest.fixture
def layout(tmp_path):
    catalog_module.reset_manifest_cache()
    return RootLayout(tmp_path / 'shared')


def test_second_scan_reads_only_changed_manifests(layout, reads):
    for i in range(5):
        _write(layout, f'r-{i}')
    assert len(RunCatalog(layout).list_runs()) == 5
    assert len(reads) == 5
    reads.clear()
    assert len(RunCatalog(layout).list_runs()) == 5
    assert reads == []
    _write(layout, 'r-2', status='partial', bump=5)
    runs = {run.run_id: run for run in RunCatalog(layout).list_runs()}
    assert reads == ['r-2.json']
    assert runs['r-2'].status == 'partial'


def test_new_deleted_and_corrupt_manifests(layout, reads):
    _write(layout, 'r-a')
    bad = layout.run_manifest_path('r-bad')
    bad.write_text('{broken', encoding='utf-8')
    assert [r.run_id for r in RunCatalog(layout).list_runs()] == ['r-a']
    reads.clear()
    RunCatalog(layout).list_runs()
    assert reads == []  # corrupt file is not re-read while unchanged
    _write(layout, 'r-bad', bump=7)  # repaired
    _write(layout, 'r-new')
    layout.run_manifest_path('r-a').unlink()
    assert {r.run_id for r in RunCatalog(layout).list_runs()} == {'r-bad', 'r-new'}


def test_periodic_full_rescan(layout, reads, monkeypatch):
    _write(layout, 'r-1')
    RunCatalog(layout).list_runs()
    reads.clear()
    clock = [catalog_module.monotonic() + catalog_module.FULL_RESCAN_SECONDS + 1]
    monkeypatch.setattr(catalog_module, 'monotonic', lambda: clock[0])
    RunCatalog(layout).list_runs()
    assert reads == ['r-1.json']


def test_tombstoned_and_status_filters_still_apply(layout):
    _write(layout, 'r-ok')
    _write(layout, 'r-fail', status='failed')
    tomb = layout.trash / '_tombstones'
    tomb.mkdir(parents=True)
    (tomb / 'r-ok.json').write_text('{}', encoding='utf-8')
    assert RunCatalog(layout).list_runs() == []
    assert [r.run_id for r in RunCatalog(layout).list_runs(statuses={'failed'})] == ['r-fail']


def test_concurrent_cold_scans_read_each_manifest_once(layout, monkeypatch):
    import threading
    import time
    for i in range(10):
        _write(layout, f'r-{i}')
    calls = []
    original = catalog_module.read_json

    def slow(path):
        calls.append(Path(path).name)
        time.sleep(0.02)
        return original(path)
    monkeypatch.setattr(catalog_module, 'read_json', slow)
    results = []
    threads = [threading.Thread(target=lambda: results.append(len(RunCatalog(layout).list_runs())))
               for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert results == [10, 10, 10]
    assert sorted(calls) == sorted(f'r-{i}.json' for i in range(10))
