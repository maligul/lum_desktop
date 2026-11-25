"""Real DuckDB/PyArrow acceptance tests for Windows normalized-run repair."""
from pathlib import Path

import pytest

pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')

from lum_app.config import AppConfig
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog


def _store_with_stage_error(layout: RootLayout) -> RunStore:
    store = RunStore(layout, 'approved_meter', '2026-10')
    record = {
        'meterId': 101, 'version': '2026-10-01T00:00:00+03:00',
        'effectiveDate': '2026-10-01T00:00:00+03:00',
        'effectiveDateStart': '2026-10-01T00:00:00+03:00',
        'effectiveDateEnd': '2026-10-31T23:59:59+03:00',
        'supply': 10.0, 'withdrawal': 20.0,
        'lossesSupply': 0.0, 'lossesWithdrawal': 0.0,
    }
    store.commit_batch({'approved_meter': [record]}, [
        {'dataset': 'approved_meter', 'source_id': 'mrc=1|meter=101',
         'status': 'success', 'row_count': 1},
    ], batch_name='raw')
    store.commit_batch({'errors': [{'request_name': 'approved_meter_normalization',
                                    'error': '[WinError 206]'}]}, [
        {'dataset': 'normalization_errors', 'source_id': 'partition=0000/0002',
         'status': 'error', 'error': '[WinError 206]'},
    ], batch_name='old-error')
    assert store.finish()['status'] == 'partial'
    return store


def _resume(store: RunStore) -> RunStore:
    resumed = RunStore(store.layout, 'approved_meter', '2026-10',
                       parameters=store.manifest['parameters'], run_id=store.run_id)
    resumed.begin_resume(expected_group='approved_meter', expected_period='2026-10',
                         expected_parameters=store.manifest['parameters'])
    return resumed


def test_real_staging_heals_previous_win206_without_changing_raw_bytes(tmp_path):
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    config.paths.local_cache_dir = str(tmp_path / 'local')
    config.etl.approved_meter_normalization_partitions = 2
    layout = RootLayout(config.common_root)
    layout.ensure()
    store = _store_with_stage_error(layout)
    raw_path = layout.root / store.manifest['datasets']['approved_meter']['files'][0]
    raw_bytes = raw_path.read_bytes()

    resumed = _resume(store)
    progress = []
    ApprovedMeterPipeline(config, layout, None)._normalize_run(
        resumed, lambda done, total, message: progress.append(message),
    )
    result = resumed.finish()
    assert result['status'] == 'success'
    assert result['error_count'] == 0
    assert result['datasets']['approved_meter_normalized']['rows'] == 1
    assert raw_path.read_bytes() == raw_bytes
    assert all('/_n/' in path for path in result['datasets']['approved_meter_normalized']['files'])
    assert len(RunCatalog(layout).files(RunCatalog(layout).get(store.run_id),
                                       'approved_meter_normalized')) == 1
    assert any('Sayaç normalizasyonu 2/2' in message for message in progress)


def test_failed_repair_does_not_clear_original_error(tmp_path, monkeypatch):
    from lum_app.etl import approved_meter as module

    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    config.paths.local_cache_dir = str(tmp_path / 'local')
    config.etl.approved_meter_normalization_partitions = 2
    layout = RootLayout(config.common_root)
    layout.ensure()
    store = _store_with_stage_error(layout)
    resumed = _resume(store)
    original_writer = module.write_parquet_atomic

    def fail_derived_only(target: Path, rows, *, metadata):
        if '_n' in Path(target).parts:
            raise OSError(206, 'synthetic Windows long path')
        return original_writer(target, rows, metadata=metadata)

    monkeypatch.setattr(module, 'write_parquet_atomic', fail_derived_only)
    ApprovedMeterPipeline(config, layout, None)._normalize_run(resumed, None)
    result = resumed.finish()
    assert result['status'] == 'partial'
    assert result['error_count'] == 1
    assert not result.get('datasets', {}).get('approved_meter_normalized', {}).get('files')
