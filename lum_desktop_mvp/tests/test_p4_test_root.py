"""v0.1.39: P4 helper reads the live root only and drives real locks on a TEST root."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import threading
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import p4_test_root as p4  # noqa: E402

from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage.run_maintenance import find_abandoned_runs  # noqa: E402
from lum_app.storage.trash import TrashService  # noqa: E402
from lum_app.storage.trash_inventory import TrashSafetyError  # noqa: E402


def _digest(folder: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(folder.rglob('*')):
        st = path.stat()
        h.update(f'{path.relative_to(folder)}|{st.st_size}|{st.st_mtime_ns}'.encode())
    return h.hexdigest()


def _live(tmp_path):
    layout = RootLayout(tmp_path / 'live')
    for i in range(5):
        run_id = f'r-live-{i}'
        base = layout.run_data_dir('monthly_summary', f'2026-0{i + 1}', run_id) / 'production'
        base.mkdir(parents=True)
        files = []
        for j in range(2):
            part = base / f'part-{j}.parquet'
            part.write_bytes(f'PAR1-{i}-{j}'.encode())
            files.append(part.relative_to(layout.root).as_posix())
        layout.run_manifest_path(run_id).parent.mkdir(parents=True, exist_ok=True)
        layout.run_manifest_path(run_id).write_text(json.dumps({
            'run_id': run_id, 'group': 'monthly_summary', 'period': f'2026-0{i + 1}',
            'status': 'success', 'parameters': {'pipeline': 'monthly_summary'},
            'datasets': {'production': {'files': files}}}), encoding='utf-8')
    config = tmp_path / 'config.toml'
    config.write_text(f"[paths]\ncommon_root_dir = '{layout.root.as_posix()}'\n", encoding='utf-8')
    return layout, config


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.delenv('LUM_COMMON_ROOT_DIR', raising=False)
    live, config = _live(tmp_path)
    before = _digest(live.root)
    test_root = tmp_path / 'p4test'
    p4cfg = tmp_path / 'config.p4.toml'
    out = tmp_path / 'reports'
    assert p4.main(['prepare', '--config', str(config), '--test-root', str(test_root),
                    '--p4-config', str(p4cfg), '--output-dir', str(out)]) == 0
    assert _digest(live.root) == before                      # live root only read
    baseline = json.loads((out / p4.BASELINE_NAME).read_text(encoding='utf-8'))
    return live, config, RootLayout(test_root), p4cfg, out / p4.BASELINE_NAME, baseline


def test_prepare_builds_isolated_root_with_scenarios(prepared):
    live, config, test, p4cfg, baseline_path, baseline = prepared
    assert (test.root / p4.MARKER).is_file()
    assert len(baseline['runs']) == 3 and baseline['files']
    assert str(test.root.as_posix()) in p4cfg.read_text(encoding='utf-8').replace('\\', '/')
    # B2.1: run 1 is referenced by another run -> move refused, bytes kept.
    with pytest.raises(TrashSafetyError):
        TrashService(test).move_to_trash(baseline['runs'][0])
    # Stuck run is a real candidate for "Takili Cekimleri Bul".
    assert [r.run_id for r in find_abandoned_runs(test)] == [baseline['stuck_run']]
    assert p4.main(['verify', '--config', str(p4cfg), '--baseline', str(baseline_path)]) == 0


def test_prepare_refuses_unsafe_targets(tmp_path, monkeypatch):
    monkeypatch.delenv('LUM_COMMON_ROOT_DIR', raising=False)
    live, config = _live(tmp_path)
    for target in (live.root, live.root / 'inside'):
        with pytest.raises(SystemExit):
            p4.main(['prepare', '--config', str(config), '--test-root', str(target),
                     '--p4-config', str(tmp_path / 'x.toml'), '--output-dir', str(tmp_path / 'o')])
    busy = tmp_path / 'busy'
    busy.mkdir()
    (busy / 'something').write_text('x')
    with pytest.raises(SystemExit):
        p4.main(['prepare', '--config', str(config), '--test-root', str(busy),
                 '--p4-config', str(tmp_path / 'x.toml'), '--output-dir', str(tmp_path / 'o')])


def test_lock_commands_need_explicit_live_flag(tmp_path, monkeypatch):
    monkeypatch.delenv('LUM_COMMON_ROOT_DIR', raising=False)
    live, config = _live(tmp_path)
    before = _digest(live.root)
    for argv in (['hold-lease', '--config', str(config), '--run-id', 'r-live-0', '--seconds', '1'],
                 ['hold-writer-lock', '--config', str(config), '--period', '2026-01', '--seconds', '1']):
        with pytest.raises(SystemExit):
            p4.main(argv)
    assert p4.main(['status', '--config', str(config)]) == 0       # read-only is fine
    assert _digest(live.root) == before
    holder = _hold(['hold-writer-lock', '--live', '--config', str(config), '--period', '2026-01',
                    '--seconds', '2'])
    with pytest.raises(TrashSafetyError, match='calisiyor'):
        TrashService(live).move_to_trash('r-live-0')
    holder.join(5)
    assert not (live.locks / 'monthly_summary_2026-01.lock').exists()   # released


def test_snapshot_and_verify_run_across_move_and_restore(tmp_path, monkeypatch):
    monkeypatch.delenv('LUM_COMMON_ROOT_DIR', raising=False)
    live, config = _live(tmp_path)
    out = tmp_path / 'reports'
    before = _digest(live.root)
    assert p4.main(['snapshot', '--config', str(config), '--run-id', 'r-live-1',
                    '--output-dir', str(out)]) == 0
    assert _digest(live.root) == before                         # snapshot is read-only
    verify = ['verify-run', '--config', str(config), '--run-id', 'r-live-1', '--output-dir', str(out)]
    service = TrashService(live)
    item = service.move_to_trash('r-live-1')
    assert p4.main(verify) == 0                                 # same bytes inside Trash
    service.restore(item['trash_id'])
    assert p4.main(verify) == 0                                 # same bytes after restore
    part = next(live.run_data_dir('monthly_summary', '2026-02', 'r-live-1').rglob('*.parquet'))
    part.write_bytes(b'changed')
    assert p4.main(verify) == 1


def _hold(argv):
    thread = threading.Thread(target=p4.main, args=(argv,), daemon=True)
    thread.start()
    time.sleep(0.5)
    return thread


def test_held_lease_and_writer_lock_block_trash_then_release(prepared):
    live, config, test, p4cfg, baseline_path, baseline = prepared
    run = baseline['runs'][1]
    doc = json.loads(test.run_manifest_path(run).read_text(encoding='utf-8'))
    holder = _hold(['hold-lease', '--config', str(p4cfg), '--run-id', run, '--seconds', '2'])
    with pytest.raises(TrashSafetyError, match='sorgulaniyor'):
        TrashService(test).move_to_trash(run)
    holder.join(5)
    holder = _hold(['hold-writer-lock', '--config', str(p4cfg), '--period', doc['period'], '--seconds', '2'])
    with pytest.raises(TrashSafetyError, match='calisiyor'):
        TrashService(test).move_to_trash(run)
    holder.join(5)
    TrashService(test).move_to_trash(run)                    # free again -> allowed
    assert p4.main(['verify', '--config', str(p4cfg), '--baseline', str(baseline_path)]) == 0


def test_verify_detects_changed_bytes(prepared):
    live, config, test, p4cfg, baseline_path, baseline = prepared
    rel = next(r for r in baseline['files'] if r.startswith('data/'))
    (test.root / rel).write_bytes(b'tampered')
    assert p4.main(['verify', '--config', str(p4cfg), '--baseline', str(baseline_path)]) == 1


def test_verify_accepts_explicitly_purged_run(prepared):
    live, config, test, p4cfg, baseline_path, baseline = prepared
    run = baseline['runs'][2]
    trashed = TrashService(test).move_to_trash(run)
    TrashService(test).permanently_delete(trashed['trash_id'], confirmed_run_id=run)
    assert p4.main(['verify', '--config', str(p4cfg), '--baseline', str(baseline_path)]) == 1
    assert p4.main(['verify', '--config', str(p4cfg), '--baseline', str(baseline_path),
                    '--expect-purged', run]) == 0
