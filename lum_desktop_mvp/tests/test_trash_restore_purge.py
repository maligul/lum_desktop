import json
import socket

import pytest

from lum_app.paths import RootLayout
from lum_app.storage.trash import TrashService
from lum_app.storage.trash_inventory import TrashSafetyError


def _run(layout, run_id='r-one'):
    directory = layout.run_data_dir('monthly_summary', '2026-09', run_id)
    directory.mkdir(parents=True)
    file = directory / 'part.parquet'
    file.write_bytes(b'PAR1-original')
    manifest = layout.run_manifest_path(run_id)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    doc = {'run_id':run_id, 'group':'monthly_summary', 'period':'2026-09',
           'status':'success', 'extracted_at':'2026-10-01T12:00:00+03:00',
           'datasets': {'production': {'files': [file.relative_to(layout.root).as_posix()]}}}
    manifest.write_text(json.dumps(doc), encoding='utf-8')
    return file, manifest


def test_restore_recovers_original_manifest_and_rows(tmp_path):
    layout = RootLayout(tmp_path)
    file, manifest = _run(layout)
    original = manifest.read_bytes()
    service = TrashService(layout)
    identifier = service.move_to_trash('r-one')['trash_id']
    result = service.restore(identifier)
    assert result['state'] == 'restored'
    assert file.read_bytes() == b'PAR1-original'
    assert manifest.read_bytes() == original
    assert not service.list_items()[0]['state'] == 'trashed'


def test_restore_collision_preserves_both_locations(tmp_path):
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    collision = layout.run_manifest_path('r-one')
    collision.write_text('unrelated')
    with pytest.raises(TrashSafetyError):
        service.restore(tid)
    assert collision.read_text() == 'unrelated'
    assert (layout.trash / tid / 'manifest.json').exists()
    assert (layout.trash / tid / 'data' / 'part.parquet').exists()


def test_restore_after_partial_network_failure_recovers(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    file, manifest = _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    replace = module.os.replace
    fail = [True]
    def crashed(src, dst):
        if str(src).endswith('manifest.json') and fail[0]:
            fail[0] = False
            raise OSError('SMB disconnected')
        return replace(src, dst)
    monkeypatch.setattr(module.os, 'replace', crashed)
    with pytest.raises(OSError):
        service.restore(tid)
    monkeypatch.setattr(module.os, 'replace', replace)
    assert service.recover_incomplete()[0]['state'] == 'restored'
    assert manifest.exists() and file.read_bytes() == b'PAR1-original'


def test_purge_requires_exact_run_id_and_blocks_active_leases(tmp_path):
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    with pytest.raises(TrashSafetyError):
        service.permanently_delete(tid, confirmed_run_id='r-other')
    lease_folder = layout.run_leases / 'r-one'
    lease_folder.mkdir(parents=True)
    (lease_folder / 'remote.json').write_text(json.dumps({
        'host': 'not-this-host', 'pid': 123, 'token': 'remote',
    }))
    with pytest.raises(TrashSafetyError):
        service.permanently_delete(tid, confirmed_run_id='r-one')
    (lease_folder / 'remote.json').unlink()
    service.permanently_delete(tid, confirmed_run_id='r-one')
    assert not (layout.trash / tid).exists()
    assert (layout.trash / 'audit' / (tid+'.json')).exists()


def test_purge_preserves_shared_references_and_writes_audit(tmp_path):
    layout = RootLayout(tmp_path)
    _, _ = _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    other_file, other_manifest = _run(layout, 'r-two')
    doc = json.loads(other_manifest.read_text())
    doc['parameters'] = {'source_run_ids': {'production': 'r-one'}}
    other_manifest.write_text(json.dumps(doc))
    with pytest.raises(TrashSafetyError):
        service.permanently_delete(tid, confirmed_run_id='r-one')
    other_manifest.unlink()
    assert other_file.exists()
    service.permanently_delete(tid, confirmed_run_id='r-one')
    assert other_file.exists()
    receipt = json.loads((layout.trash / 'audit' / (tid+'.json')).read_text())
    assert receipt['run_id'] == 'r-one'


def test_purge_never_traverses_symlink(tmp_path):
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    outside = tmp_path / 'external-valuable.txt'
    outside.write_text('keep')
    link = layout.trash / tid / 'data' / 'symlink.txt'
    try:
        link.symlink_to(outside)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows symlink creation requires privilege')
        raise
    with pytest.raises(TrashSafetyError):
        service.permanently_delete(tid, confirmed_run_id='r-one')
    assert outside.read_text() == 'keep'


def test_interrupted_purge_retains_journal_for_idempotent_recovery(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    item = layout.trash / tid
    old_rmtree = module.shutil.rmtree
    once = [True]
    def interrupted(path, *args, **kwargs):
        if once[0]:
            once[0] = False
            if Path(path) == item:
                # An unsafe whole-tree deletion may lose the journal first.
                (item / 'journal.json').unlink()
            elif Path(path) == item / 'data':
                (item / 'data' / 'part.parquet').unlink()
            raise OSError('share dropped during purge')
        return old_rmtree(path, *args, **kwargs)
    from pathlib import Path
    monkeypatch.setattr(module.shutil, 'rmtree', interrupted)
    with pytest.raises(OSError):
        service.permanently_delete(tid, confirmed_run_id='r-one')
    assert (item / 'journal.json').exists(), 'partial purge must retain its recovery journal'
    monkeypatch.setattr(module.shutil, 'rmtree', old_rmtree)
    assert service.recover_incomplete()[0]['state'] == 'purging'
    assert not item.exists()
    assert (layout.trash / 'audit' / (tid + '-complete.json')).exists()


def test_crash_between_final_journal_removal_and_directory_cleanup_recovers(tmp_path, monkeypatch):
    from pathlib import Path
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    item = layout.trash / tid
    normal_rmdir = Path.rmdir
    failed = [False]
    def fail_once(path):
        if Path(path) == item and not failed[0]:
            failed[0] = True
            raise OSError('network unavailable after last file moved')
        return normal_rmdir(path)
    monkeypatch.setattr(Path, 'rmdir', fail_once)
    with pytest.raises(OSError):
        service.permanently_delete(tid, confirmed_run_id='r-one')
    assert failed[0]
    monkeypatch.setattr(Path, 'rmdir', normal_rmdir)
    result = service.recover_incomplete()
    assert not item.exists()
    assert (layout.trash / 'audit' / (tid + '-complete.json')).exists()


def test_restore_rejects_nested_symlink_without_moving_archived_data(tmp_path):
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    outside = tmp_path / 'private-outside.txt'
    outside.write_text('must not become active data')
    archive = layout.trash / tid / 'data'
    try:
        (archive / 'nested-link').symlink_to(outside)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows privilege required for symlinks')
        raise
    with pytest.raises(TrashSafetyError):
        service.restore(tid)
    assert (archive / 'part.parquet').exists()
    assert not layout.run_data_dir('monthly_summary', '2026-09', 'r-one').exists()
    assert service.list_items()[0]['state'] == 'trashed'
    assert outside.read_text() == 'must not become active data'


def test_purge_recovery_after_archive_folder_removed_and_before_epoch_write(tmp_path, monkeypatch):
    layout = RootLayout(tmp_path)
    _run(layout)
    service = TrashService(layout)
    tid = service.move_to_trash('r-one')['trash_id']
    import lum_app.storage.trash as module
    normal_epoch = module.TrashService._epoch_bump
    once = [True]

    def crash_after_archive_deleted(instance):
        if once[0]:
            once[0] = False
            raise OSError('SMB disconnect after archive directory removal')
        return normal_epoch(instance)

    monkeypatch.setattr(module.TrashService, '_epoch_bump', crash_after_archive_deleted)
    with pytest.raises(OSError):
        service.permanently_delete(tid, confirmed_run_id='r-one')
    assert not (layout.trash / tid).exists()
    assert (layout.trash / '_pending_purges' / (tid + '.json')).is_file()
    monkeypatch.setattr(module.TrashService, '_epoch_bump', normal_epoch)
    results = service.recover_incomplete()
    assert any(item['trash_id'] == tid for item in results)
    assert not (layout.trash / tid).exists()
    assert not (layout.trash / '_pending_purges' / (tid + '.json')).exists()
    assert (layout.trash / 'audit' / (tid + '-complete.json')).is_file()
