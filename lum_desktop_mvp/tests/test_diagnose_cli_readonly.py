from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_lum_health.py'
# The original v0.1.33 probe tool (--only/--probe-timeout) is kept only in the
# user's local folder; v0.1.35's storage diagnosis is diagnose_lum_storage.py.
pytestmark = pytest.mark.skipif(
    not SCRIPT.is_file() or '--probe-timeout' not in SCRIPT.read_text(encoding='utf-8'),
    reason='Orijinal v0.1.33 diagnose_lum_health.py yok; yerel yedekten geri yukleyin',
)


def test_cli_produces_read_only_local_reports(tmp_path: Path):
    root = tmp_path / 'shared'
    manifest_dir = root / 'manifests' / 'runs'
    manifest_dir.mkdir(parents=True)
    run_id = 'r-20261111T161353-8afdc0b6'
    manifest = {
        'run_id': run_id, 'group': 'approved_meter', 'period': '2026-10',
        'status': 'partial', 'error_count': 1, 'finished_at': '2026-11-11T13:40:00+00:00',
        'datasets': {'approved_meter': {'rows': 3, 'files': []}},
    }
    (manifest_dir / (run_id + '.json')).write_text(json.dumps(manifest), encoding='utf-8')
    config = tmp_path / 'config.toml'
    config.write_text(f'[paths]\ncommon_root_dir = "{root.as_posix()}"\n', encoding='utf-8')
    before = sorted((str(p.relative_to(root)), p.read_bytes()) for p in root.rglob('*') if p.is_file())
    dest = tmp_path / 'local_output'
    proc = subprocess.run([
        sys.executable, str(SCRIPT), '--config', str(config), '--period', '2026-10',
        '--run-id', run_id, '--only', 'manifest,catalog', '--probe-timeout', '10',
        '--output-dir', str(dest),
    ], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    report = json.loads((dest / 'lum_health_report.json').read_text(encoding='utf-8'))
    assert report['results']['manifest']['result']['status'] == 'partial'
    assert report['results']['catalog']['result']['sampled_manifests'] == 1
    assert (dest / 'lum_health_report.md').exists()
    after = sorted((str(p.relative_to(root)), p.read_bytes()) for p in root.rglob('*') if p.is_file())
    assert after == before
