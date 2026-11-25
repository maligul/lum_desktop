from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import threading
import pytest
import requests

from lum_app.api.client import ApiClient
from lum_app.config import HttpConfig
from lum_app.errors import ApiError


class Provider:
    def __init__(self):
        self.calls = []
        self.invalidations = 0

    def get(self, force_refresh=False):
        self.calls.append(force_refresh)
        return 'private-token'

    def invalidate(self):
        self.invalidations += 1


class Response:
    def __init__(self, code=200, payload=None, *, broken=False, history=None):
        self.status_code = code
        self.payload = payload if payload is not None else {'status': '200', 'body': {'content': {'items': []}}}
        self.broken = broken
        self.elapsed = timedelta(milliseconds=20)
        self.content = json.dumps(self.payload).encode('utf-8')
        self.text = self.content.decode()
        self.raw = type('Raw', (), {})()
        if history is not None:
            self.raw.retries = type('Retries', (), {'history': [None] * history})()

    def json(self):
        if self.broken:
            raise ValueError('invalid JSON')
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


class Session:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.mark.parametrize('code,expected', [(200, 'success'), (403, 'error'), (429, 'error'), (500, 'error')])
def test_safe_telemetry_reports_success_and_http_errors(code, expected):
    events = []
    client = ApiClient(HttpConfig(max_attempts=1), Provider(), diagnostic_sink=events.append)
    client._local.session = Session(Response(code), Response(code))
    with client.diagnostic_context(dataset='consumption', source_id='123', page=1):
        if code == 200:
            assert client.post_json('https://secret.example/t?token=abc', {'id': 123})['status'] == '200'
        else:
            with pytest.raises(ApiError):
                client.post_json('https://secret.example/t?token=abc', {'id': 123})
    assert len(events) == (2 if code == 403 else 1)
    event = events[-1]
    assert event['result'] == expected
    assert event['status_code'] == code
    assert event['source_id'] == '123' and event['dataset'] == 'consumption'
    assert event['page'] == 1
    assert event['transport_retry_count'] is None
    assert all(event[key] >= 0 for key in ('tgt_seconds', 'http_seconds', 'json_seconds', 'validation_seconds'))
    assert event['body_bytes'] > 0
    assert event['response_elapsed_seconds'] == pytest.approx(.02)
    serialized = json.dumps(event)
    for secret in ('private-token', 'secret.example', 'token=abc', 'items'):
        assert secret not in serialized


def test_auth_retry_emits_two_safe_events_and_preserves_calls():
    events = []
    provider = Provider()
    client = ApiClient(HttpConfig(max_attempts=1), provider, diagnostic_sink=events.append)
    client._local.session = Session(Response(401), Response(200, history=2))
    with client.diagnostic_context(dataset='production', source_id='55'):
        assert client.post_json('url', {'id': 55})['status'] == '200'
    assert provider.calls == [False, True]
    assert provider.invalidations == 1
    assert [e['result'] for e in events] == ['auth_refresh', 'success']
    assert [e['auth_attempt'] for e in events] == [1, 2]
    assert [e['transport_retry_count'] for e in events] == [None, 2]


def test_no_sink_keeps_request_semantics_and_sink_failure_isolated():
    provider = Provider()
    client = ApiClient(HttpConfig(), provider)
    fake = Session(Response())
    client._local.session = fake
    assert client.post_json('url', {'id': 9})['status'] == '200'
    assert fake.calls[0][2]['headers']['TGT'] == 'private-token'
    assert fake.calls[0][2]['json'] == {'id': 9}

    def fail(event):
        raise RuntimeError('sink failed')

    client = ApiClient(HttpConfig(), Provider(), diagnostic_sink=fail)
    client._local.session = Session(Response())
    with client.diagnostic_context(dataset='consumption', source_id='10'):
        assert client.post_json('url', {'id': 10})['status'] == '200'
    assert client.diagnostic_lost_count == 1


@pytest.mark.parametrize('response_or_error,expected', [
    (Response(200, broken=True), 'error'),
    (Response(200, payload={'status': '500'}), 'error'),
    (requests.ReadTimeout('Read timed out'), 'error'),
])
def test_invalid_json_service_status_and_timeouts_emit_error(response_or_error, expected):
    events = []
    client = ApiClient(HttpConfig(), Provider(), diagnostic_sink=events.append)
    client._local.session = Session(response_or_error)
    with client.diagnostic_context(dataset='consumption', source_id='12'):
        with pytest.raises(ApiError):
            client.post_json('url', {'id': 12})
    assert len(events) == 1
    assert events[0]['result'] == expected


def test_parallel_trace_contexts_do_not_mix():
    events = []
    lock = threading.Lock()

    def collect(event):
        with lock:
            events.append(event)

    client = ApiClient(HttpConfig(), Provider(), diagnostic_sink=collect)
    client._new_session = lambda: Session(Response(), Response())

    def work(source_id):
        with client.diagnostic_context(dataset='consumption', source_id=source_id, page=1):
            client.post_json('url', {'id': source_id})
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(work, ['101', '202']))
    assert {event['source_id'] for event in events} == {'101', '202'}
    assert all(event['dataset'] == 'consumption' for event in events)


def test_nested_context_restores_outer_context():
    events = []
    client = ApiClient(HttpConfig(), Provider(), diagnostic_sink=events.append)
    client._local.session = Session(Response(), Response())
    with client.diagnostic_context(dataset='production', source_id='first'):
        with client.diagnostic_context(dataset='consumption', source_id='second'):
            client.post_json('url', {'id': 2})
        client.post_json('url', {'id': 1})
    assert [e['source_id'] for e in events] == ['second', 'first']
