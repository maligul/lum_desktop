"""v0.1.45 screen 4: adaptive parallelism, 'veri yok' status, stall cutter."""
from contextlib import contextmanager
from pathlib import Path
import threading
from typing import Any

import pyarrow.parquet as pq

from lum_app.api.client import ApiError
from lum_app.config import AppConfig
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout

NOT_FOUND = ('Webservis isteği başarısız: HTTP 400 (POST https://x); servis yanıtı: '
             '{"status": "400 BAD_REQUEST", "errors": [{"errorCode": "(VAL)LUY-389", '
             '"errorMessage": "Saatlik detay kaydı bulunamadı."}]}')
TIMEOUT = ("Webservis isteği başarısız: HTTPSConnectionPool(host='epys', port=443): "
           "Read timed out. (read timeout=30)")


class Client:
    """Fake EPYS: 'nf' IDs -> not found, 'stall' IDs time out unless the long timeout is used."""

    def __init__(self, stall_always=()):
        self.local = threading.local()
        self.timeouts: list[float | None] = []
        self.stall_always = set(stall_always)
        self.lock = threading.Lock()

    @contextmanager
    def read_timeout(self, seconds):
        previous = getattr(self.local, 'timeout', None)
        self.local.timeout = seconds
        try:
            yield
        finally:
            self.local.timeout = previous

    def post_all_pages(self, url, payload, *, page_size, max_pages=10000):
        source = str(payload['id'])
        timeout = getattr(self.local, 'timeout', None)
        with self.lock:
            self.timeouts.append(timeout)
        if source.startswith('nf'):
            raise ApiError(NOT_FOUND)
        if source.startswith('stall') and (timeout is not None or source in self.stall_always):
            raise ApiError(TIMEOUT)
        return [{'id': source, 'hour': h, 'withdrawal': 1.0} for h in range(3)]


def _setup(tmp_path: Path, ids: list[str], **etl):
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    config.auth.cas_url = 'https://cas.example.test'
    config.services.hourly_consumption_url = 'hourly-consumption'
    config.etl.hourly_local_staging = False
    for key, value in etl.items():
        setattr(config.etl, key, value)
    layout = RootLayout(config.common_root)
    layout.ensure()
    summary = RunStore(layout, 'monthly_summary', '2026-11')
    summary.commit_batch({'consumption': [{'id': value} for value in ids]},
                         [{'dataset': 'consumption', 'source_id': 's', 'status': 'success'}],
                         batch_name='summary')
    summary.finish()
    return config, layout


def _run(config, layout, client):
    messages: list[str] = []
    manifest = HourlyDetailPipeline(config, layout, client).run(
        '2026-11', datasets=('consumption',), refresh_mode='full',
        progress=lambda _d, _t, message: messages.append(message))
    return manifest, messages


def _errors(layout, manifest):
    files = [layout.root / path for path in manifest['datasets']['errors']['files']]
    return [row for path in files for row in pq.read_table(path).to_pylist()]


def test_not_found_is_kept_filterable_and_run_is_success(tmp_path):
    config, layout = _setup(tmp_path, ['a1', 'a2', 'nf1'], hourly_adaptive_max_workers=0)
    manifest, messages = _run(config, layout, Client())
    assert manifest['status'] == 'success'
    assert manifest['datasets']['consumption']['rows'] == 6
    rows = _errors(layout, manifest)
    assert [(r['_lum_source_id'], r['error_kind']) for r in rows] == [('nf1', 'veri_yok')]
    assert any('veri yok (EPYS): 1' in m for m in messages)


def test_stalled_request_is_cut_short_and_retried_at_the_end(tmp_path):
    config, layout = _setup(tmp_path, ['a1', 'stall1', 'a2'], hourly_read_timeout_seconds=30,
                            hourly_adaptive_max_workers=0)
    client = Client()
    manifest, messages = _run(config, layout, client)
    assert manifest['status'] == 'success'
    assert manifest['datasets']['consumption']['rows'] == 9
    assert 30 in client.timeouts                       # first pass: short timeout
    assert None in client.timeouts                     # retry pass: normal timeout
    assert any('yeniden deneniyor' in m for m in messages)


def test_request_stalling_twice_becomes_an_error(tmp_path):
    config, layout = _setup(tmp_path, ['a1', 'stall1'], hourly_read_timeout_seconds=30,
                            hourly_adaptive_max_workers=0)
    manifest, _ = _run(config, layout, Client(stall_always={'stall1'}))
    assert manifest['status'] == 'partial'
    rows = _errors(layout, manifest)
    assert [(r['_lum_source_id'], r['error_kind']) for r in rows] == [('stall1', 'hata')]


def test_adaptive_parallelism_is_reported(tmp_path):
    ids = [f'a{i}' for i in range(60)]
    config, layout = _setup(tmp_path, ids, hourly_max_workers=4, hourly_adaptive_max_workers=12)
    manifest, messages = _run(config, layout, Client())
    assert manifest['status'] == 'success'
    assert manifest['adaptive_concurrency']['initial'] == 4
    assert manifest['adaptive_concurrency']['maximum'] == 12
    assert any('Uyarlamalı paralellik: 4 ile başlıyor' in m for m in messages)
    assert any('paralel ' in m for m in messages if 'ID/sn' in m)


def test_screen1_group_without_data_is_veri_yok_not_partial(tmp_path):
    from lum_app.etl.monthly import MonthlySummaryPipeline

    luy154 = NOT_FOUND.replace('(VAL)LUY-389', '(VAL)LUY-154')

    class MonthlyClient:
        def iter_pages(self, url, payload, *, page_size):
            yield 1, self.post_all_pages(url, payload, page_size=page_size), 1

        def post_all_pages(self, url, payload, *, page_size, max_pages=10000):
            if url == 'tax':
                return [{'facilityGroupDetailId': 11}, {'facilityGroupDetailId': 650706}]
            if payload['facilityGroupDetailId'] == 650706:
                raise ApiError(luy154)
            return [{'id': 1100, 'meterId': 11, 'value': 1.5}]

    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    config.auth.cas_url = 'https://cas.example.test'
    config.services.all_tax_no_url = 'tax'
    config.services.monthly_production_url = 'prod'
    config.services.monthly_consumption_url = 'cons'
    config.services.monthly_irregularity_url = 'irr'
    config.etl.max_workers = 2
    config.etl.hourly_local_staging = False
    layout = RootLayout(config.common_root)
    layout.ensure()
    manifest = MonthlySummaryPipeline(config, layout, MonthlyClient()).run('2026-11')
    assert manifest['status'] == 'success'
    rows = _errors(layout, manifest)
    assert {r['error_kind'] for r in rows} == {'veri_yok'} and len(rows) == 3
