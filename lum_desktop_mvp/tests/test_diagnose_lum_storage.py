"""Read-only guarantees of scripts/diagnose_lum_storage.py (no shared-root writes)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from diagnose_lum_storage import findings, stats_ms, validate_output_dir  # noqa: E402


def _tree_digest(folder: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(folder.rglob('*')):
        st = path.stat()
        h.update(f'{path.relative_to(folder)}|{st.st_size}|{st.st_mtime_ns}'.encode())
    return h.hexdigest()


def _make_root(root: Path) -> None:
    runs = root / 'manifests' / 'runs'
    runs.mkdir(parents=True)
    for i, status in enumerate(['success', 'failed', 'partial']):
        run_id = f'20260801T000000Z_{i:04d}'
        (runs / f'{run_id}.json').write_text(json.dumps({
            'run_id': run_id, 'group': 'monthly_summary', 'period': '2026-08',
            'status': status, 'extracted_at': f'2026-08-0{i+1}T00:00:00+03:00',
            'datasets': {'production': {'files': [f'data/x{i}.parquet'], 'columns': []}},
        }), encoding='utf-8')


def test_output_dir_inside_root_is_rejected(tmp_path):
    root = tmp_path / 'shared'
    root.mkdir()
    with pytest.raises(ValueError):
        validate_output_dir(root / 'reports', root)
    with pytest.raises(ValueError):
        validate_output_dir(root, root)
    assert validate_output_dir(tmp_path / 'local', root) == (tmp_path / 'local').resolve()


def test_stats_ms_and_findings_are_robust():
    assert stats_ms([]) == {'count': 0}
    assert stats_ms([0.001, 0.003])['max_ms'] == 3.0
    notes = findings({'catalog': {'list_runs_cold': {'mean_ms': 2000}},
                      'manifests': {'manifest_count': 10, 'invisible_status_count': 5}})
    assert any('arka planda' in n for n in notes) and any('gosterilmeyen' in n for n in notes)


def test_cli_is_read_only_and_masks_root(tmp_path):
    pytest.importorskip('duckdb')
    root = tmp_path / 'shared'
    _make_root(root)
    config = tmp_path / 'config.toml'
    config.write_text(f"[paths]\ncommon_root_dir = '{root.as_posix()}'\n", encoding='utf-8')
    before = _tree_digest(root)
    out = tmp_path / 'reports'
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
    proc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'diagnose_lum_storage.py'),
                           '--config', str(config), '--output-dir', str(out), '--repeat', '1'],
                          cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _tree_digest(root) == before
    assert not (root / 'locks').exists() and not (root / 'data').exists()
    report_text = next(out.glob('lum_health_*.json')).read_text(encoding='utf-8')
    assert str(root) not in report_text
    report = json.loads(report_text)
    assert report['read_only'] is True and report['epys_requests'] == 0
    assert report['manifests']['manifest_count'] == 3
    assert report['manifests']['invisible_status_count'] == 1


def test_permanent_guards_are_not_reported_as_stale(tmp_path):
    from diagnose_lum_storage import section_housekeeping
    from lum_app.config import AppConfig
    from lum_app.paths import RootLayout
    layout = RootLayout(tmp_path)
    layout.locks.mkdir(parents=True)
    old = 1_000_000_000
    for name in ('monthly_summary_2026-05.lock.guard', 'catalog-trash-epoch.json',
                 'approved_meter_2026-08.lock.orphaned.20260921T115533Z', 'hourly_2026-08.lock'):
        path = layout.locks / name
        path.write_text('x', encoding='utf-8')
        os.utime(path, (old, old))
    report = section_housekeeping(layout, AppConfig())
    assert report['permanent_guard_files'] == 2
    assert [i['name'] for i in report['locks_older_than_stale_hours']] == ['hourly_2026-08.lock']
    assert report['orphaned_or_stale_lock_names'] == ['approved_meter_2026-08.lock.orphaned.20260921T115533Z']


def test_trash_probe_is_read_only(tmp_path):
    pytest.importorskip('duckdb')
    root = tmp_path / 'shared'
    _make_root(root)
    for i in range(3):
        run_dir = root / 'data' / 'monthly_summary' / 'period=2026-08' / f'run_id=20260801T000000Z_{i:04d}' / 'production'
        run_dir.mkdir(parents=True)
        (run_dir / f'x{i}.parquet').write_bytes(b'x')
    runs = root / 'manifests' / 'runs'
    for i in range(3):
        path = runs / f'20260801T000000Z_{i:04d}.json'
        doc = json.loads(path.read_text(encoding='utf-8'))
        doc['datasets'] = {'production': {'files': [
            f'data/monthly_summary/period=2026-08/run_id=20260801T000000Z_{i:04d}/production/x{i}.parquet']}}
        path.write_text(json.dumps(doc), encoding='utf-8')
    config = tmp_path / 'config.toml'
    config.write_text(f"[paths]\ncommon_root_dir = '{root.as_posix()}'\n", encoding='utf-8')
    before = _tree_digest(root)
    out = tmp_path / 'reports'
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
    proc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'diagnose_lum_storage.py'),
                           '--config', str(config), '--output-dir', str(out), '--repeat', '1',
                           '--trash'], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _tree_digest(root) == before            # no lock, journal, tombstone or move
    assert not (root / 'locks').exists() and not (root / 'trash').exists()
    report = json.loads(next(out.glob('lum_health_*.json')).read_text(encoding='utf-8'))
    trash = report['trash']
    assert trash['retained_manifests']['count'] == 3
    assert trash['reference_scan']['files_total'] == 3       # every run tree is scanned
    assert trash['reference_scan']['run_trees'] == 3
    probe = trash['inventory_probe']
    assert probe['timed_out'] is False and probe['inventory']['file_count'] == 1
