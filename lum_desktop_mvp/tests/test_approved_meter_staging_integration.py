"""Windows integration: local partitions must preserve raw-meter normalization."""
import pytest

pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')

from lum_app.config import AppConfig
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import QueryEngine


def test_approved_meter_local_partition_normalization_is_complete(tmp_path):
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    config.etl.approved_meter_normalization_partitions = 4
    layout = RootLayout(config.common_root)
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-09')
    original = [
        {
            'meterId': meter_id, 'version': '2026-09-01T00:00:00+03:00',
            'effectiveDate': '2026-09-01T00:00:00+03:00',
            'effectiveDateStart': '2026-09-01T00:00:00+03:00',
            'effectiveDateEnd': '2026-09-30T23:59:59+03:00',
            'supply': float(meter_id), 'withdrawal': float(meter_id * 2),
            'lossesSupply': 0.0, 'lossesWithdrawal': 0.0,
        }
        for meter_id in (100, 101, 102, 103, 104, 105)
    ]
    store.commit_batch({'approved_meter': original}, [
        {'dataset': 'approved_meter', 'source_id': str(row['meterId']),
         'status': 'success', 'row_count': 1}
        for row in original
    ])
    progress = []
    ApprovedMeterPipeline(config, layout, object())._normalize_run(
        store, lambda done, total, stage: progress.append((done, total, stage)),
    )
    finalized = store.finish()
    assert finalized['status'] == 'success'
    run = RunCatalog(layout).get(finalized['run_id'])
    files = RunCatalog(layout).files(run, 'approved_meter_normalized')
    source = QueryEngine.parquet_source(files)
    with QueryEngine().connect() as conn:
        result = conn.execute(
            f'SELECT meterId, CAST(supply AS DOUBLE) FROM ({source}) ORDER BY meterId'
        ).fetchall()
    assert len(result) == 6
    assert {int(row[0]): row[1] for row in result} == {i: float(i) for i in range(100, 106)}
    assert any('Yerel diskte' in item[2] for item in progress)
    staging_root = config.local_cache / 'approved_meter_staging'
    assert not list(staging_root.glob('lum-meter-*'))
