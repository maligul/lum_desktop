import pytest
pytest.importorskip('pyarrow')
pytest.importorskip('duckdb')

from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.storage.run_use import has_live_read_leases
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.storage.catalog import RunInfo


def _run_info(layout, run_id='r-source'):
    path = layout.run_manifest_path(run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{}')
    return RunInfo(run_id=run_id, group='monthly_summary', period='2026-09', status='success',
                   extracted_at='', started_at='', finished_at=None, error_count=0,
                   datasets={}, manifest_path=path)


def test_hourly_source_scan_holds_upstream_read_lease(tmp_path, monkeypatch):
    import lum_app.etl.hourly as module
    layout=RootLayout(tmp_path)
    src=_run_info(layout)
    client=object()
    pipe=HourlyDetailPipeline(AppConfig(), layout, client)
    pipe._pinned_run_ids={'production':'r-source'}
    monkeypatch.setattr(pipe.catalog, 'get', lambda *a: src)
    monkeypatch.setattr(pipe.catalog, 'files', lambda *a: [tmp_path/'fake.parquet'])
    monkeypatch.setattr(module, 'distinct_values', lambda *a: (
        [15] if has_live_read_leases(layout, src.run_id) else pytest.fail('upstream not leased')))
    assert pipe._source_ids('2026-09', 'production') == [15]
    assert not has_live_read_leases(layout, src.run_id)


def test_meter_pair_source_scan_holds_summary_read_lease(tmp_path, monkeypatch):
    import lum_app.etl.approved_meter as module
    layout=RootLayout(tmp_path)
    src=_run_info(layout)
    pipe=ApprovedMeterPipeline(AppConfig(), layout, object())
    monkeypatch.setattr(pipe.catalog, 'get', lambda *a: src)
    monkeypatch.setattr(pipe.catalog, 'files', lambda *a: [tmp_path/'fake.parquet'])
    monkeypatch.setattr(module, 'distinct_pairs', lambda *a: (
        [(100, '40Z0002001887103')] if has_live_read_leases(layout, src.run_id)
        else pytest.fail('summary not leased')))
    assert len(pipe._pairs_from_summary('2026-09', 'r-source')) == 2
    assert not has_live_read_leases(layout, src.run_id)
