"""Integration coverage for EPYS null-version retry and screen-3 join.

Runs with the real DuckDB/PyArrow dependencies on the target Windows environment.
"""
from pathlib import Path

import pytest

pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')

from lum_app.config import AppConfig
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.etl.writer import write_parquet_atomic
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import QueryEngine


def test_approved_meter_pipeline_writes_latest_version_from_null_retry(tmp_path: Path):
    config = AppConfig()
    config.auth.cas_url = 'https://example.invalid'
    config.services.approved_meter_url = 'https://example.invalid/meters'
    config.etl.approved_meter_request_sleep_seconds = 0
    config.etl.approved_meter_max_workers = 1
    config.etl.approved_meter_normalization_partitions = 1
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()

    class Client:
        def __init__(self):
            self.payloads = []

        def post_all_pages(self, url, payload, *, page_size):
            self.payloads.append(payload)
            if payload['isLastVersion'] is True:
                return []
            assert payload['isLastVersion'] is None
            return [
                dict(meterId=1823999, effectiveDate=payload['period'],
                     version='2026-09-01T00:00:00+03:00',
                     effectiveDateStart='2026-09-01T00:00:00+03:00',
                     effectiveDateEnd='2026-09-30T23:59:59+03:00',
                     supply=0, withdrawal=100, lossesSupply=0, lossesWithdrawal=100),
                dict(meterId=1823999, effectiveDate=payload['period'],
                     version='2026-09-15T00:00:00+03:00',
                     effectiveDateStart='2026-09-01T00:00:00+03:00',
                     effectiveDateEnd='2026-09-30T23:59:59+03:00',
                     supply=0, withdrawal=250, lossesSupply=0, lossesWithdrawal=250),
            ]

    client = Client()
    manifest = ApprovedMeterPipeline(config, layout, client).run(
        '2026-09', meter_pairs=[(9, '40Z000001823999E')]
    )
    assert manifest['status'] == 'success'
    assert [p['isLastVersion'] for p in client.payloads] == [True, None]
    run = RunCatalog(layout).get(manifest['run_id'])
    engine = QueryEngine()
    raw = engine.page(engine.parquet_source(RunCatalog(layout).files(run, 'approved_meter')))
    names = [col.name for col in raw.columns]
    assert raw.total_rows == 1
    assert raw.rows[0][names.index('version')] == '2026-09-15T00:00:00+03:00'
    norm = engine.page(engine.parquet_source(RunCatalog(layout).files(run, 'approved_meter_normalized')))
    normalized_names = [col.name for col in norm.columns]
    assert norm.total_rows == 1
    assert norm.rows[0][normalized_names.index('withdrawal')] == 250


def test_legacy_saved_summary_eic_is_joined_without_rewriting_parquet(tmp_path: Path):
    summary_path = tmp_path / 'summary.parquet'
    meter_path = tmp_path / 'meter.parquet'
    write_parquet_atomic(summary_path, [
        {'meterId': None, 'uniqueId': '40Z000001823999E', 'production': 14},
        {'meterId': '888', 'uniqueId': '40Z0002001887103', 'production': 19},
    ], metadata={'_lum_period': '2026-09'})
    write_parquet_atomic(meter_path, [
        {'meterId': 1823999, 'supply': 14},
        {'meterId': 888, 'supply': 19},
    ], metadata={'_lum_period': '2026-09'})
    engine = QueryEngine()
    source = engine.parquet_source((summary_path,))
    derived = engine.summary_with_meter_fallback(
        source, meter_column='meterId', eic_columns=('uniqueId', 'eic')
    )
    joined = engine.merged_source(
        derived, engine.parquet_source((meter_path,)),
        summary_meter_id='meterId', meter_meter_id='meterId',
    )
    page = engine.page(joined)
    names = [column.name for column in page.columns]
    observed = {
        (row[names.index('summary__meterId')], row[names.index('meter__supply')])
        for row in page.rows
    }
    assert observed == {('1823999', 14), ('888', 19)}
    assert summary_path.is_file()  # The derived ID is a SQL-only projection.
