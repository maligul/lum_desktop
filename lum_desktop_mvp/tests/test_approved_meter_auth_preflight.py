"""Approved-meter preflight must authenticate before scanning any Parquet files."""
from types import SimpleNamespace

import pytest

pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')

from lum_app.api.client import ApiClient
from lum_app.config import AppConfig
from lum_app.etl.approved_meter import ApprovedMeterPipeline
from lum_app.paths import RootLayout


def test_invalid_tgt_fails_before_manifest_or_parquet_scan(tmp_path, monkeypatch):
    config = AppConfig()
    config.auth.cas_url = 'https://cas-qa.epias.com.tr/cas'
    config.services.approved_meter_url = 'https://epys-qa.epias.com.tr/meter'
    layout = RootLayout(tmp_path)
    events = []

    class Provider:
        def get(self, force_refresh=False):
            events.append('tgt')
            raise RuntimeError('CAS rejected')

    client = ApiClient(config.http, Provider())
    pipeline = ApprovedMeterPipeline(config, layout, client)

    def forbid_scan(*args, **kwargs):
        raise AssertionError('Parquet scan was called before CAS authorization')

    monkeypatch.setattr(pipeline, '_pairs_from_summary', forbid_scan)
    with pytest.raises(RuntimeError, match='CAS rejected'):
        pipeline.run('2026-09', progress=lambda _d, _t, message: events.append(message))
    assert 'tgt' in events
    assert events.index('tgt') > 0
    assert 'CAS/TGT' in ''.join(str(x) for x in events)
    assert not list(tmp_path.rglob('r-*.json'))
