from copy import deepcopy
from pathlib import Path

from lum_app.api.client import ApiClient
from lum_app.config import AppConfig
from lum_app.etl.approved_meter_hourly import (
    ApprovedMeterHourlyPipeline,
    ApprovedMeterPhaseHourlyPipeline,
)
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
import lum_app.etl.hourly as hourly_module


def test_pagination_honors_total_pages_even_with_server_cap():
    client = object.__new__(ApiClient)
    seen = []
    def post(url, payload):
        seen.append(deepcopy(payload))
        return {"body": {"content": {"items": [{"id": payload['page']['number']}],
                                     "totalPages": 3}}}
    client.post_json = post
    assert len(client.post_all_pages('fake', {}, page_size=1000)) == 3
    assert [p['page']['number'] for p in seen] == [1, 2, 3]


def test_hourly_meter_keeps_versions_and_periods(tmp_path: Path, monkeypatch):
    config = AppConfig()
    config.auth.cas_url = "fake"
    config.services.approved_meter_hourly_url = 'fake'
    config.etl.hourly_staging_dir = str(tmp_path / 'staging')
    config.etl.hourly_pending_factor = 10
    config.etl.hourly_write_queue_size = 5
    config.etl.approved_meter_hourly_pending_factor = 3
    config.etl.approved_meter_hourly_write_queue_size = 1
    config.etl.hourly_checkpoint_every = 1
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-08')
    rows = [
        {'effectiveDate': '2026-08-01T00:00:00+03:00', 'version': v, 'meterId': 17,
         'readingType': {'key': 'STANDARD', 'value': 'Diğer'}}
        for v in ['2026-08-01T00:00:00+03:00','2026-09-01T00:00:00+03:00']
    ]
    rows.append({'effectiveDate': '2026-05-01T00:00:00+03:00',
                 'version': '2026-06-01T00:00:00+03:00', 'meterId': 345,
                 'readingType': {'key': 'STANDARD', 'value': 'Diğer'}})
    store.commit_batch({'approved_meter': rows + rows[:1]}, [])
    store.finish()
    class Client:
        def __init__(self): self.calls = []
        def iter_pages(self, url, payload, *, page_size, method):
            self.calls.append((deepcopy(payload), page_size, method))
            yield 1, [{'value': 42}], 1
    client = Client()
    observed = {}
    original = hourly_module.bounded_parallel_map

    def recording_map(function, items, *, max_workers, pending_factor, **_scheduler_extras):  # on_idle (v0.1.44)
        observed['pending_factor'] = pending_factor
        yield from original(function, items, max_workers=max_workers,
                            pending_factor=pending_factor)

    monkeypatch.setattr(hourly_module, 'bounded_parallel_map', recording_map)
    messages = []
    pipeline = ApprovedMeterHourlyPipeline(config, layout, client)
    result = pipeline.run('2026-08', progress=lambda _done, _total, message: messages.append(message))
    assert result['status'] == 'success'
    assert result['datasets']['meter_hourly']['rows'] == 3
    assert len(client.calls) == 3
    assert observed == {'pending_factor': 3}
    assert any('yazma kuyruğu:' in message and '/1' in message for message in messages)
    assert any('yerel Parquet' in message and 'ortak alana kopya' in message
               and 'manifest' in message for message in messages)
    assert {(p['period'], p['version'], p['meterId']) for p, _, _ in client.calls} == {
        (r['effectiveDate'], r['version'], r['meterId']) for r in rows
    }
    assert all(method == 'POST' and size == 800
               for p, size, method in client.calls)
    pipeline.run('2026-08')
    assert len(client.calls) == 3


def test_old_approved_meter_rows_without_effective_date_are_not_queried(tmp_path: Path):
    import pytest

    config = AppConfig()
    config.services.approved_meter_hourly_url = 'fake'
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-08')
    store.commit_batch({'approved_meter': [{
        'version': '2026-09-01T00:00:00+03:00', 'meterId': 123,
        'Okuma Tipi': 'OTHER',
    }]}, [])
    store.finish()
    pipeline = ApprovedMeterHourlyPipeline(config, layout, None)
    with pytest.raises(ValueError, match='effectiveDate.*zorunludur'):
        pipeline._source_ids('2026-08', 'meter_hourly')


def test_hourly_request_period_uses_raw_effective_date(tmp_path: Path):
    config = AppConfig()
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-08')
    store.commit_batch({'approved_meter': [{
        'effectiveDate': '2026-05-01T00:00:00+03:00',
        '_lum_request_period': '2026-08-01T00:00:00+03:00',
        'version': '2026-06-01T00:00:00+03:00', 'meterId': 345,
        'Okuma Tipi': 'THREE_PHASE',
    }]}, [])
    store.finish()
    pipeline = ApprovedMeterPhaseHourlyPipeline(config, layout, None)
    keys = pipeline._source_ids('2026-08', 'meter_hourly')
    assert pipeline.request_payload(keys[0])['period'] == '2026-05-01T00:00:00+03:00'


def test_missing_effective_date_in_raw_row_stops_before_any_hourly_request(tmp_path: Path):
    import pytest

    config = AppConfig()
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-06')
    store.commit_batch({'approved_meter': [
        {'effectiveDate': '2026-06-01T00:00:00+03:00', 'meterId': 456,
         'version': '2026-09-01T00:00:00+03:00', 'Okuma Tipi': 'OTHER'},
        {'effectiveDate': None, 'meterId': 123,
         'version': '2026-09-01T00:00:00+03:00', 'Okuma Tipi': 'THREE_PHASE'},
    ]}, [])
    store.finish()
    with pytest.raises(ValueError, match='effectiveDate boş: meterId=123'):
        ApprovedMeterPhaseHourlyPipeline(config, layout, None)._source_ids('2026-06', 'meter_hourly')


def test_reading_type_routes_to_separate_services_and_runs(tmp_path: Path):
    config = AppConfig()
    config.auth.cas_url = 'fake'
    config.services.approved_meter_hourly_url = 'standard-service'
    config.services.approved_meter_phase_hourly_url = 'phase-service'
    config.etl.hourly_staging_dir = str(tmp_path / 'staging')
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-06')
    rows = [
        {'meterId': 123, 'effectiveDate': '2026-06-01T00:00:00+03:00',
         'version': '2026-09-01T00:00:00+03:00',
         'readingType': {'key': 'THREE_PHASE', 'value': 'Üç Zamanlı'}},
        {'meterId': 345, 'effectiveDate': '2026-05-01T00:00:00+03:00',
         'version': '2026-06-01T00:00:00+03:00',
         'readingType': {'key': 'SINGLE_PHASE', 'value': 'Tek Zamanlı'}},
        {'meterId': 678, 'effectiveDate': '2026-06-01T00:00:00+03:00',
         'version': '2026-06-01T00:00:00+03:00',
         'readingType': {'key': 'OTHER', 'value': 'Diğer'}},
    ]
    store.commit_batch({'approved_meter': rows + rows[:1]}, [])
    store.finish()

    class Client:
        def __init__(self): self.calls = []
        def iter_pages(self, url, payload, *, page_size, method):
            self.calls.append((url, deepcopy(payload), method))
            yield 1, [{'value': 42}], 1

    client = Client()
    standard = ApprovedMeterHourlyPipeline(config, layout, client)
    phase = ApprovedMeterPhaseHourlyPipeline(config, layout, client)
    assert standard.run('2026-06')['datasets']['meter_hourly']['rows'] == 1
    assert phase.run('2026-06')['datasets']['meter_hourly']['rows'] == 2
    assert {(url, payload['meterId']) for url, payload, method in client.calls} == {
        ('standard-service', 678), ('phase-service', 123), ('phase-service', 345)
    }
    assert all(method == 'POST' for _, _, method in client.calls)
    assert standard.GROUP != phase.GROUP
    assert {(p['period'], p['version'], p['meterId']) for _, p, _ in client.calls} == {
        (r['effectiveDate'], r['version'], r['meterId']) for r in rows
    }
    standard.run('2026-06')
    phase.run('2026-06')
    assert len(client.calls) == 3  # missing modu her grupta ayrı tamamlanmış kayıtları atlar


def test_reading_type_uses_enriched_key_when_nested_field_is_absent(tmp_path: Path):
    config = AppConfig()
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-06')
    store.commit_batch({'approved_meter': [
        {'meterId': 123, 'effectiveDate': '2026-06-01T00:00:00+03:00',
         'version': '2026-09-01T00:00:00+03:00', 'Okuma Tipi': 'SINGLE_PHASE'},
    ]}, [])
    store.finish()
    assert ApprovedMeterHourlyPipeline(config, layout, None)._source_ids(
        '2026-06', 'meter_hourly') == []
    assert len(ApprovedMeterPhaseHourlyPipeline(config, layout, None)._source_ids(
        '2026-06', 'meter_hourly')) == 1


def test_conflicting_reading_types_for_same_tuple_fail_closed(tmp_path: Path):
    import pytest

    config = AppConfig()
    layout = RootLayout(tmp_path / 'common')
    layout.ensure()
    store = RunStore(layout, 'approved_meter', '2026-06')
    base = {'meterId': 123, 'effectiveDate': '2026-06-01T00:00:00+03:00',
            'version': '2026-09-01T00:00:00+03:00'}
    store.commit_batch({'approved_meter': [
        {**base, 'readingType': {'key': 'THREE_PHASE'}},
        {**base, 'readingType': {'key': 'OTHER'}},
    ]}, [])
    store.finish()
    with pytest.raises(ValueError, match='çelişen okuma tipleri'):
        ApprovedMeterHourlyPipeline(config, layout, None)._source_ids('2026-06', 'meter_hourly')


def test_get_sends_nested_json_and_refreshes_auth():
    from lum_app.config import HttpConfig
    class Auth:
        def get(self, force_refresh=False): return 'test'
        def invalidate(self): pass
    calls = []
    class Response:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {'body': {'content': {'items': []}}}
    class Session:
        def request(self, method, url, **kwargs):
            calls.append((method, kwargs['json']))
            return Response()
    client = ApiClient(HttpConfig(), Auth())
    client._local.session = Session()
    payload = {'meterId': 17, 'period': 'p', 'version': 'v', 'page': {'number': 1, 'size': 800}}
    list(client.iter_pages('fake', payload, page_size=800, method='GET'))
    assert calls == [('GET', payload)]


def test_http_400_keeps_epys_validation_details():
    import pytest
    import requests

    from lum_app.config import HttpConfig
    from lum_app.errors import ApiError

    class Auth:
        def get(self, force_refresh=False): return 'test'

    response = requests.Response()
    response.status_code = 400
    response.url = 'https://example.test/hourly/get'
    response._content = (b'{"status":400,"correlationId":"abc123",'
                         b'"errors":[{"message":"invalid version"}]}')

    class Session:
        def request(self, method, url, **kwargs):
            assert method == 'POST'
            return response

    client = ApiClient(HttpConfig(), Auth())
    client._local.session = Session()
    with pytest.raises(ApiError, match='invalid version') as error:
        client.post_json(response.url, {'meterId': 17})
    assert 'HTTP 400' in str(error.value)
    assert 'abc123' in str(error.value)


def test_missing_items_is_error_not_empty():
    import pytest

    from lum_app.errors import ApiError
    client = object.__new__(ApiClient)
    client.post_json = lambda *args: {'body': {'content': {'data': [{'value': 10}]}}}
    with pytest.raises(ApiError, match='items yok'):
        client.post_all_pages('fake', {}, page_size=800)


def test_meter_payload_keeps_each_tuple():
    import json
    pipeline = ApprovedMeterHourlyPipeline(AppConfig(), None, None)
    for period, version, meter in [
        ('2026-08-01', '2026-09-01', 123),
        ('2026-08-01', '2026-08-01', 321),
        ('2026-07-01', '2026-08-01', 123),
    ]:
        payload = pipeline.request_payload(json.dumps([period, version, meter]))
        assert payload == {'period': period, 'version': version, 'meterId': meter,
                           'page': {'number': 1, 'size': 800}}
