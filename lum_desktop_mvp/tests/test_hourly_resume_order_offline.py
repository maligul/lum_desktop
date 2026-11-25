"""Check stop/resume order invariants using the real ETL and manifest code.

Fake file bytes replace Parquet only; no DuckDB, PyArrow, EPYS, or Qt required.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


RUNNER = r'''
import json, sys, types
from pathlib import Path

writer = types.ModuleType('lum_app.etl.writer')
def write_parquet_atomic(path, rows, *, metadata):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows), encoding='utf-8')
    return len(rows)
def parquet_columns(path):
    return [{'name': 'id', 'data_type': 'BIGINT'}]
def copy_file_atomic(src, dst):
    import shutil
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
writer.write_parquet_atomic = write_parquet_atomic
writer.parquet_columns = parquet_columns
writer.copy_file_atomic = copy_file_atomic
sys.modules['lum_app.etl.writer'] = writer

query = types.ModuleType('lum_app.storage.query')
query.ColumnInfo = type('ColumnInfo', (), {})
query.QueryEngine = type('QueryEngine', (), {})
query.quote_identifier = lambda value: '"' + str(value) + '"'
sys.modules['lum_app.storage.query'] = query

from lum_app.config import AppConfig
from lum_app.etl.cancellation import CancellationToken
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout

ids = json.loads(sys.argv[2])
layout = RootLayout(Path(sys.argv[1]))
config = AppConfig()
config.auth.cas_url = 'https://cas.example.invalid'
config.services.hourly_production_url = 'fake-hourly'
config.etl.hourly_max_workers = 1
config.etl.hourly_pending_factor = 1
config.etl.hourly_checkpoint_every = 1
config.etl.hourly_local_staging = False

parent = RunStore(layout, 'monthly_summary', '2026-09')
parent.commit_batch({'production': [{'id': n} for n in ids]}, [])
parent.finish()

def ids_from_original_run(self, period, dataset):
    pinned = self.catalog.get(self._pinned_run_ids[dataset])
    return [row['id'] for path in self.catalog.files(pinned, dataset)
            for row in json.loads(path.read_text(encoding='utf-8'))]
HourlyDetailPipeline._source_ids = ids_from_original_run

class FakeClient:
    def __init__(self, token=None):
        self.token = token
        self.calls = []
    def post_all_pages(self, url, payload, *, page_size):
        source_id = payload['id']
        self.calls.append(source_id)
        if self.token is not None and len(self.calls) == 2:
            self.token.request()
        return [{'id': source_id, 'value': 1}]

stop = CancellationToken()
initial_client = FakeClient(stop)
first = HourlyDetailPipeline(config, layout, initial_client).run(
    '2026-09', datasets=('production',), refresh_mode='full', cancellation=stop,
)
newer = RunStore(layout, 'monthly_summary', '2026-09')
newer.commit_batch({'production': [{'id': 999}]}, [])
newer.finish()
resumed_client = FakeClient()
resumed = HourlyDetailPipeline(config, layout, resumed_client).run(
    '2026-09', datasets=('production',), refresh_mode='full', resume_run_id=first['run_id'],
)
print(json.dumps({
    'original_calls': initial_client.calls, 'resumed_calls': resumed_client.calls,
    'first_rows': first['datasets']['production']['rows'],
    'final_rows': resumed['datasets']['production']['rows'],
    'first_status': first['status'], 'final_status': resumed['status'],
    'first_run_id': first['run_id'], 'final_run_id': resumed['run_id'],
    'original_source_run': parent.run_id,
    'final_source_run': resumed['parameters']['source_run_ids']['production'],
}))
'''


@pytest.mark.parametrize('ids', [[1, 4, 2, 3], [3, 1, 2]])
def test_resume_completes_unordered_source_ids_without_duplicates_or_repinning(tmp_path, ids):
    project_root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, '-c', RUNNER, str(tmp_path), json.dumps(ids)],
        text=True, capture_output=True, timeout=30,
        env={**os.environ, 'PYTHONPATH': str(project_root / 'src')},
    )
    assert result.returncode == 0, result.stdout + '\n' + result.stderr
    observed = json.loads(result.stdout)
    assert observed['original_calls'] == ids[:2]
    all_calls = observed['original_calls'] + observed['resumed_calls']
    assert len(observed['resumed_calls']) == len(ids) - 2
    assert len(all_calls) == len(ids)
    assert set(all_calls) == set(ids)
    assert len(set(all_calls)) == len(ids)
    assert 999 not in all_calls
    assert observed['first_rows'] == 2
    assert observed['final_rows'] == len(ids)
    assert observed['first_status'] == 'stopped_partial'
    assert observed['final_status'] == 'success'
    assert observed['first_run_id'] == observed['final_run_id']
    assert observed['final_source_run'] == observed['original_source_run']
