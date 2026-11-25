"""Destructive operations report stages without bypassing the real safeguards."""
import json

from lum_app.paths import RootLayout
from lum_app.storage.trash import TrashService


def test_move_reports_scan_and_commit_progress_and_preserves_bytes(tmp_path, monkeypatch):
    layout = RootLayout(tmp_path)
    run_dir = layout.run_data_dir('monthly_summary', '2026-09', 'r-progress')
    run_dir.mkdir(parents=True)
    part = run_dir / 'part-0000.parquet'
    part.write_bytes(b'PAR1-unique-data')
    manifest = layout.run_manifest_path('r-progress')
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'run_id': 'r-progress', 'group': 'monthly_summary', 'period': '2026-09',
        'status': 'success',
        'datasets': {'production': {'files': [part.relative_to(layout.root).as_posix()]}},
    }), encoding='utf-8')
    # The catalog epoch helper imports DuckDB; the filesystem transaction itself
    # is kept real and asserted, without a DuckDB dependency in this unit test.
    monkeypatch.setattr(TrashService, '_epoch_bump', lambda self: None)
    events = []
    service = TrashService(layout)
    outcome = service.move_to_trash('r-progress', progress=lambda stage, count: events.append((stage, count)))

    assert outcome['state'] == 'trashed'
    assert (layout.trash / outcome['trash_id'] / 'data' / 'part-0000.parquet').read_bytes() == b'PAR1-unique-data'
    assert not manifest.exists()
    stages = [name for name, _ in events]
    assert 'lock' in stages and 'files' in stages and 'references' in stages
    assert 'moving' in stages and stages[-1] == 'complete'


def test_progress_signal_failure_after_journal_cannot_interrupt_move(tmp_path, monkeypatch):
    layout = RootLayout(tmp_path)
    folder = layout.run_data_dir('monthly_summary', '2026-09', 'r-signal')
    folder.mkdir(parents=True)
    part = folder/'part.parquet'
    part.write_bytes(b'PAR1-intact')
    manifest = layout.run_manifest_path('r-signal')
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        'run_id':'r-signal', 'group':'monthly_summary', 'period':'2026-09',
        'status':'success',
        'datasets':{'production':{'files':[part.relative_to(layout.root).as_posix()]}},
    }))
    monkeypatch.setattr(TrashService, '_epoch_bump', lambda self: None)

    def broken_ui_signal(stage, count):
        if stage == 'moving':
            raise RuntimeError('GUI was closed during background work')

    outcome = TrashService(layout).move_to_trash('r-signal', progress=broken_ui_signal)
    assert outcome['state'] == 'trashed'
    assert (layout.trash/outcome['trash_id']/'data'/'part.parquet').read_bytes() == b'PAR1-intact'
    assert not manifest.exists()
    assert not (layout.trash/'_tombstones'/'r-signal.json').exists()


def test_move_scans_owned_files_once_while_locked(tmp_path, monkeypatch):
    import lum_app.storage.trash as module
    layout = RootLayout(tmp_path)
    folder = layout.run_data_dir('monthly_summary', '2026-09', 'r-once')
    folder.mkdir(parents=True)
    file = folder/'part.parquet'
    file.write_bytes(b'PAR1-once')
    mf = layout.run_manifest_path('r-once')
    mf.parent.mkdir(parents=True)
    mf.write_text(json.dumps({
        'run_id':'r-once','group':'monthly_summary','period':'2026-09',
        'status':'success',
        'datasets':{'production':{'files':[file.relative_to(layout.root).as_posix()]}},
    }))
    monkeypatch.setattr(TrashService, '_epoch_bump', lambda self: None)
    original = module.build_deletion_inventory
    scanned = []
    def tracked(*args, **kwargs):
        scanned.append(args[1])
        return original(*args, **kwargs)
    monkeypatch.setattr(module, 'build_deletion_inventory', tracked)

    outcome = TrashService(layout).move_to_trash('r-once')

    assert outcome['state'] == 'trashed'
    assert scanned == ['r-once']  # one full ownership/dependency scan under writer lock
