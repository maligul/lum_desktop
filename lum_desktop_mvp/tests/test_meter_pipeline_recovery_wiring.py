"""Integration boundary: ApprovedMeterPipeline uses the single-ID recovery correctly."""

from collections import Counter
from threading import Lock

import pytest


def test_failed_group_persists_successful_singles_then_resumes_only_failed(tmp_path):
    pytest.importorskip('duckdb')
    pytest.importorskip('pyarrow')
    from lum_app.config import AppConfig
    from lum_app.etl.approved_meter import ApprovedMeterPipeline, MeterRequestTask
    from lum_app.paths import RootLayout

    class Store:
        period = '2026-09'
        def __init__(self):
            self.batches = []
            self.latest = {}
        def completed_keys(self):
            return {key for key, outcome in self.latest.items()
                    if outcome['status'] in {'success', 'empty', 'skipped'}}
        def commit_batch(self, data, outcomes, *, batch_name, **_kwargs):  # staging_dir, timings (v0.1.44)
            self.batches.append((data, outcomes))
            self.latest.update({(o['dataset'], o['source_id']): o for o in outcomes})

    lock = Lock()
    calls = []
    retry_is_up = False

    class Client:
        def post_all_pages(self, url, payload, *, page_size):
            ids = tuple(payload['meterIds'])
            with lock:
                calls.append(ids)
            if len(ids) > 1:
                raise RuntimeError('HTTP 400')
            if ids == (2,) and not retry_is_up:
                raise RuntimeError('ID 2 temporarily failed')
            return [
                {'meterId': ids[0], 'effectiveDate': payload['period'], 'version': 3,
                 'effectiveDateStart': '2026-09-01T00:00:00+03:00',
                 'effectiveDateEnd': '2026-09-30T23:59:59+03:00',
                 'supply': 12, 'withdrawal': 0, 'lossesSupply': 12, 'lossesWithdrawal': 0}
            ]

    config = AppConfig()
    config.services.approved_meter_url = 'fake'
    config.etl.approved_meter_max_workers = 1
    config.etl.approved_meter_request_sleep_seconds = 0
    config.etl.approved_meter_checkpoint_every = 1
    layout = RootLayout(tmp_path)
    layout.ensure()
    pipeline = ApprovedMeterPipeline(config, layout, Client())
    store = Store()
    task = MeterRequestTask(7, (1, 2, 3))
    pipeline._fetch_tasks(store, [task], [], None)
    assert calls == [(1, 2, 3), (1,), (2,), (3,)]
    first_raw = store.batches[0][0]['approved_meter']
    assert {r['meterId'] for r in first_raw} == {1, 3}
    assert ('approved_meter', 'mrc=7|meter=2') not in store.completed_keys()
    assert ('approved_meter', 'mrc=7|meter=1') in store.completed_keys()
    assert len(store.batches[0][0]['errors']) == 1

    retry_is_up = True
    pipeline._fetch_tasks(store, [task], [], None)
    assert calls[-1] == (2,)
    assert calls.count((1,)) == 1
    assert calls.count((3,)) == 1
    assert store.batches[-1][0]['approved_meter'][0]['meterId'] == 2
    assert {r['meterId'] for batch, _ in store.batches for r in batch['approved_meter']} == {1,2,3}
    assert all(k in store.completed_keys() for k in [
        ('approved_meter', 'mrc=7|meter=1'),
        ('approved_meter', 'mrc=7|meter=2'),
        ('approved_meter', 'mrc=7|meter=3'),
    ])
