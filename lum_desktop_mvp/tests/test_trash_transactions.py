import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.trash import TrashService
from lum_app.storage.trash_inventory import TrashSafetyError
from lum_app.storage.run_use import run_read_lease


def add_run(layout, run_id='r-one', *, group='monthly_summary', period='2026-09', status='success'):
    folder = layout.run_data_dir(group, period, run_id)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / 'part-1.parquet'
    part.write_bytes(b'PAR1-original-rows')
    payload = {'run_id':run_id, 'group':group, 'period':period, 'status':status,
               'started_at':'2026-09-01T00:00:00+03:00','extracted_at':'2026-10-01T00:00:00+03:00',
               'datasets': {'production': {'files': [part.relative_to(layout.root).as_posix()]}}}
    layout.run_manifest_path(run_id).parent.mkdir(parents=True, exist_ok=True)
    layout.run_manifest_path(run_id).write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
    return part, payload


def test_trash_hides_manifest_and_keeps_parquet_byte_identical(tmp_path):
    layout = RootLayout(tmp_path)
    part, _ = add_run(layout)
    original_manifest = layout.run_manifest_path('r-one').read_bytes()
    result = TrashService(layout).move_to_trash('r-one')
    assert result['state'] == 'trashed'
    assert not part.exists()
    assert not layout.run_manifest_path('r-one').exists()
    archived = layout.trash / result['trash_id']
    assert (archived / 'manifest.json').read_bytes() == original_manifest
    assert (archived / 'data' / 'part-1.parquet').read_bytes() == b'PAR1-original-rows'
    assert RunCatalog(layout).list_runs() == []


def test_crash_after_tombstone_recoverable(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    add_run(layout)
    real_replace = module.os.replace
    fail = [True]
    def broken(src, dst):
        if str(src).endswith('run_id=r-one') and fail[0]:
            fail[0] = False
            raise PermissionError('temporary network error')
        return real_replace(src, dst)
    monkeypatch.setattr(module.os, 'replace', broken)
    with pytest.raises(PermissionError):
        TrashService(layout).move_to_trash('r-one')
    assert layout.run_manifest_path('r-one').exists()
    assert (layout.trash / '_tombstones' / 'r-one.json').is_file()
    assert RunCatalog(layout).list_runs() == []
    monkeypatch.setattr(module.os, 'replace', real_replace)
    report = TrashService(layout).recover_incomplete()
    assert any(item['state'] == 'trashed' for item in report)
    assert not layout.run_manifest_path('r-one').exists()


def test_crash_after_data_moved_recovers_to_trashed(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    add_run(layout)
    real_replace = module.os.replace
    fail = [True]
    def broken(src, dst):
        if str(src).endswith('r-one.json') and fail[0]:
            fail[0] = False
            raise OSError('network interruption after moving data')
        return real_replace(src, dst)
    monkeypatch.setattr(module.os, 'replace', broken)
    with pytest.raises(OSError):
        TrashService(layout).move_to_trash('r-one')
    monkeypatch.setattr(module.os, 'replace', real_replace)
    assert TrashService(layout).recover_incomplete()[0]['state'] == 'trashed'


def test_collision_recovery_never_overwrites(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    add_run(layout)
    real = module.os.replace
    def broken(src, dst):
        if str(src).endswith('r-one.json'):
            raise OSError('injected failure')
        return real(src, dst)
    monkeypatch.setattr(module.os, 'replace', broken)
    with pytest.raises(OSError):
        TrashService(layout).move_to_trash('r-one')
    monkeypatch.setattr(module.os, 'replace', real)
    # Re-create the original directory after crash to make a conflict.
    folder = layout.run_data_dir('monthly_summary','2026-09','r-one')
    folder.mkdir(parents=True)
    (folder/'intruder.txt').write_bytes(b'unrelated')
    results = TrashService(layout).recover_incomplete()
    assert results[0]['state'] == 'blocked'
    assert (folder/'intruder.txt').read_bytes() == b'unrelated'
    assert layout.run_manifest_path('r-one').exists()


def test_two_concurrent_delete_attempts_one_wins(tmp_path):
    layout = RootLayout(tmp_path)
    add_run(layout)
    service = TrashService(layout)
    def invoke(_):
        try:
            return service.move_to_trash('r-one')['state']
        except (TrashSafetyError, OSError):
            return 'rejected'
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(invoke, range(2)))
    assert outcomes.count('trashed') == 1
    assert outcomes.count('rejected') == 1


def test_external_client_cache_invalidated_by_trash_epoch(tmp_path):
    layout = RootLayout(tmp_path)
    add_run(layout)
    catalog = RunCatalog(layout, cache_ttl=1000)
    assert len(catalog.list_runs()) == 1
    TrashService(layout).move_to_trash('r-one')
    assert catalog.cache_is_stale()
    assert catalog.list_runs() == []


def test_permission_error_preserves_journal_and_active_data(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    part, _ = add_run(layout)
    real_replace = module.os.replace
    def fail_move(src, dst):
        if str(src).endswith('run_id=r-one'):
            raise PermissionError('access denied')
        return real_replace(src, dst)
    monkeypatch.setattr(module.os, 'replace', fail_move)
    with pytest.raises(PermissionError):
        TrashService(layout).move_to_trash('r-one')
    assert part.read_bytes() == b'PAR1-original-rows'
    assert layout.run_manifest_path('r-one').exists()
    assert TrashService(layout).list_items()[0]['state'] in {'tombstoned', 'blocked'}


def test_active_read_lease_and_running_run_rejected(tmp_path):
    layout = RootLayout(tmp_path)
    add_run(layout)
    with run_read_lease(layout, ('r-one',)):
        with pytest.raises(TrashSafetyError):
            TrashService(layout).move_to_trash('r-one')
    layout.run_manifest_path('r-one').unlink()
    add_run(layout, status='running')
    with pytest.raises(TrashSafetyError):
        TrashService(layout).move_to_trash('r-one')
