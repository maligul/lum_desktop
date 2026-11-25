"""Offline regression for Windows path 206 and repair of an existing partial run.

Fake DuckDB/Parquet bytes exercise the real RunStore publication and same-run
resume logic. No EPYS, Qt, DuckDB or PyArrow is required for this test.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


RUNNER = r'''
import json, sys, types
from pathlib import Path
import pandas as pd

writer = types.ModuleType('lum_app.etl.writer')
def write_parquet_atomic(path, rows, *, metadata):
    path = Path(path)
    if len(str(path)) >= 255:
        raise OSError(206, 'Windows MAX_PATH synthetic error')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, default=str), encoding='utf-8')
    return len(rows)
writer.write_parquet_atomic = write_parquet_atomic
writer.parquet_columns = lambda path: [{'name': 'meterId', 'data_type': 'BIGINT'}]
writer.copy_file_atomic = lambda src, dst: None
sys.modules['lum_app.etl.writer'] = writer

query = types.ModuleType('lum_app.storage.query')
class ColumnInfo:
    def __init__(self, name, data_type):
        self.name, self.data_type = name, data_type
class Connection:
    def __enter__(self): return self
    def __exit__(self, *args): return None
    def execute(self, sql): return self
    def df(self): return pd.DataFrame([{'meterId': 101, 'withdrawal': 3.0}])
class QueryEngine:
    @staticmethod
    def parquet_source(paths): return 'SELECT * FROM fake_parquet'
    def columns(self, source): return [ColumnInfo('meterId', 'BIGINT')]
    def connect(self): return Connection()
query.ColumnInfo = ColumnInfo
query.QueryEngine = QueryEngine
query.quote_identifier = lambda value: '"' + value + '"'
sys.modules['lum_app.storage.query'] = query

staging = types.ModuleType('lum_app.etl.meter_staging')
def stage_meter_partitions(connection, source, meter, parts, dest):
    directory = Path(dest) / '_lum_internal_normalization_partition=0'
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'raw.parquet').write_bytes(b'PAR1')
def partition_files(dest, partition):
    directory = Path(dest) / f'_lum_internal_normalization_partition={partition}'
    return sorted(directory.glob('*.parquet'))
def verify_staged_partitions(dest, count):
    assert partition_files(dest, 0)
staging.stage_meter_partitions = stage_meter_partitions
staging.partition_files = partition_files
staging.verify_staged_partitions = verify_staged_partitions
sys.modules['lum_app.etl.meter_staging'] = staging
normalizer = types.ModuleType('lum_app.etl.meter_normalize')
normalizer.normalize_approved_meter_frame = lambda df: df
sys.modules['lum_app.etl.meter_normalize'] = normalizer

from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.etl.run_store import RunStore
from lum_app.etl.approved_meter import ApprovedMeterPipeline

root = Path(sys.argv[1])
while len(str(root)) < 111:
    root /= 'd'
layout = RootLayout(root)
config = AppConfig()
config.paths.common_root_dir = str(root)
config.paths.local_cache_dir = str(Path(sys.argv[2]))
config.etl.approved_meter_normalization_partitions = 1
layout.ensure()

first = RunStore(layout, 'approved_meter', '2026-10')
first.commit_batch({'approved_meter':[{'meterId':101, 'withdrawal':3.0}]},
                   [{'dataset':'approved_meter', 'source_id':'mrc=1|meter=101',
                     'status':'success', 'row_count':1}], batch_name='raw')
raw_path = root / first.manifest['datasets']['approved_meter']['files'][0]
raw_bytes = raw_path.read_bytes()
error_dataset = ('approved_meter' if sys.argv[3] == 'cli-reject-request-error'
                 else 'normalization_errors')
first.commit_batch({'errors':[{'error':'[WinError 206] old deep path error'}]},
    [{'dataset': error_dataset, 'source_id': ('mrc=1|meter=999' if error_dataset == 'approved_meter'
                                            else 'partition=0000/0001'),
      'status':'error', 'error':'[WinError 206]'}], batch_name='err')
failed = first.finish()
assert failed['status'] == 'partial'

if sys.argv[3] in {'cli-preview', 'cli-execute', 'cli-reject-request-error', 'cli-interrupt'}:
    config_file = Path(sys.argv[2]) / 'test-config.toml'
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text('[paths]\ncommon_root_dir = ' + json.dumps(str(root)) +
                           '\nlocal_cache_dir = ' + json.dumps(str(Path(sys.argv[2]))) + '\n',
                           encoding='utf-8')
    sys.path.insert(0, str(Path(sys.argv[4]) / 'scripts'))
    from retry_approved_meter_normalization import main as repair_main
    params = ['--config', str(config_file), '--period', '2026-10',
              '--run-id', failed['run_id']]
    old_manifest = first.manifest_path.read_bytes()
    if sys.argv[3] == 'cli-interrupt':
        def raise_interrupt(*args, **kwargs):
            raise KeyboardInterrupt()
        ApprovedMeterPipeline._normalize_run = raise_interrupt
        try:
            repair_main(params + ['--execute'])
        except KeyboardInterrupt:
            recovered = json.loads(first.manifest_path.read_text(encoding='utf-8'))
            assert recovered['status'] == 'partial', recovered
            assert recovered['error_count'] == 1
            print('Interrupted normalization preserves partial status')
            raise SystemExit(0)
        raise AssertionError('Interrupt not propagated')
    if sys.argv[3] == 'cli-reject-request-error':
        try:
            repair_main(params + ['--execute'])
        except ValueError:
            assert first.manifest_path.read_bytes() == old_manifest
            print('Request error cannot be reclassified as normalization recovery')
            raise SystemExit(0)
        raise AssertionError('Unsafe repair was allowed')
    status = repair_main(params + (['--execute'] if sys.argv[3] == 'cli-execute' else []))
    assert status == 0
    if sys.argv[3] == 'cli-preview':
        assert first.manifest_path.read_bytes() == old_manifest
        print('Preview did not modify shared run')
        raise SystemExit(0)
    updated = json.loads(first.manifest_path.read_text(encoding='utf-8'))
    assert updated['status'] == 'success', updated
    assert updated['error_count'] == 0, updated
    assert updated['datasets']['approved_meter_normalized']['rows'] == 1
    assert raw_path.read_bytes() == raw_bytes
    print('Repaired without any EPYS calls')
    raise SystemExit(0)

resumed = RunStore(layout, 'approved_meter', '2026-10',
                   parameters=failed['parameters'], run_id=failed['run_id'])
resumed.begin_resume(expected_group='approved_meter', expected_period='2026-10',
                     expected_parameters=failed['parameters'])
progress = []
ApprovedMeterPipeline(config, layout, object())._normalize_run(
    resumed, lambda done,total,msg: progress.append(msg))
finished = resumed.finish()
assert raw_path.read_bytes() == raw_bytes
assert finished['status'] == 'success', finished
assert finished['error_count'] == 0, finished
assert finished['datasets']['approved_meter']['rows'] == 1
assert finished['datasets']['approved_meter_normalized']['rows'] == 1
assert len(finished['datasets']['approved_meter_normalized']['files']) == 1
normalized_path = root / finished['datasets']['approved_meter_normalized']['files'][0]
assert normalized_path.exists()
assert len(str(normalized_path)) < 240
assert finished['run_id'] == failed['run_id']
assert any('Sayaç normalizasyonu 1/1' in msg for msg in progress)
print('Recovered normalized rows:', finished['datasets']['approved_meter_normalized']['rows'])
'''


def test_long_unc_equivalent_output_can_recover_a_partial_run_without_epys(tmp_path):
    project = Path(__file__).resolve().parents[1]
    process = subprocess.run(
        [sys.executable, '-c', RUNNER, str(tmp_path / 'common'), str(tmp_path / 'local'), 'direct', str(project)],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
    )
    assert process.returncode == 0, process.stdout + '\n' + process.stderr
    assert 'Recovered normalized rows: 1' in process.stdout


def test_repair_command_preview_does_not_touch_run(tmp_path):
    project = Path(__file__).resolve().parents[1]
    process = subprocess.run(
        [sys.executable, '-c', RUNNER, str(tmp_path / 'common'), str(tmp_path / 'local'),
         'cli-preview', str(project)],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
    )
    assert process.returncode == 0, process.stdout + '\n' + process.stderr
    assert 'Preview did not modify shared run' in process.stdout


def test_repair_command_execute_uses_only_existing_parquet_and_preserves_run_id(tmp_path):
    project = Path(__file__).resolve().parents[1]
    process = subprocess.run(
        [sys.executable, '-c', RUNNER, str(tmp_path / 'common'), str(tmp_path / 'local'),
         'cli-execute', str(project)],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
    )
    assert process.returncode == 0, process.stdout + '\n' + process.stderr
    assert 'Repaired without any EPYS calls' in process.stdout


def test_repair_refuses_request_errors_instead_of_masking_them(tmp_path):
    project = Path(__file__).resolve().parents[1]
    process = subprocess.run(
        [sys.executable, '-c', RUNNER, str(tmp_path / 'common'), str(tmp_path / 'local'),
         'cli-reject-request-error', str(project)],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
    )
    assert process.returncode == 0, process.stdout + '\n' + process.stderr
    assert 'Request error cannot be reclassified' in process.stdout


def test_interrupted_repair_preserves_retryable_partial_run(tmp_path):
    project = Path(__file__).resolve().parents[1]
    process = subprocess.run(
        [sys.executable, '-c', RUNNER, str(tmp_path / 'common'), str(tmp_path / 'local'),
         'cli-interrupt', str(project)],
        capture_output=True, text=True, timeout=30,
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
    )
    assert process.returncode == 0, process.stdout + '\n' + process.stderr
    assert 'Interrupted normalization preserves partial status' in process.stdout
