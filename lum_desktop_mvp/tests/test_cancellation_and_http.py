from __future__ import annotations
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
from lum_app.api.client import ApiClient
from lum_app.config import HttpConfig
from lum_app.etl.cancellation import CancellationToken, CancellationRequested


def test_request_is_idempotent_and_timestamp_stable():
    token = CancellationToken()
    assert token.requested is False and token.requested_at is None
    token.request()
    first = token.requested_at
    token.request()
    assert token.requested and token.requested_at == first
    assert datetime.fromisoformat(first).tzinfo is not None
    with pytest.raises(CancellationRequested):
        token.raise_if_requested()


def test_post_all_pages_stops_before_second_page():
    client = object.__new__(ApiClient)
    token = CancellationToken()
    client._cancellation = token
    requests_sent = []
    def post(url, payload):
        requests_sent.append(payload['page']['number'])
        return {'body': {'content': {'items': [{'id': 10}], 'totalPages': 3}}}
    client.post_json = post
    pages = client.iter_pages('dummy', {}, page_size=1)
    assert next(pages)[0] == 1
    token.request()
    with pytest.raises(CancellationRequested):
        next(pages)
    assert requests_sent == [1]


class Provider:
    def get(self, force_refresh=False): return 'ticket'
    def invalidate(self): pass


class Response:
    status_code = 401
    def raise_for_status(self): pass


def test_traced_and_plain_auth_retry_do_not_send_after_stop():
    for traced in (False, True):
        token = CancellationToken()
        client = ApiClient(HttpConfig(), Provider(),
                           diagnostic_sink=(lambda _: None) if traced else None,
                           cancellation=token)
        calls = []
        def send(*args, **kwargs):
            calls.append(1)
            token.request()
            return Response()
        client._local.session = SimpleNamespace(request=send)
        if traced:
            with client.diagnostic_context(dataset='production', source_id='9'):
                with pytest.raises(CancellationRequested):
                    client.post_json('https://local', {'x': 1})
        else:
            with pytest.raises(CancellationRequested):
                client.post_json('https://local', {'x': 1})
        assert calls == [1]


def test_non_cancelled_request_payload_unchanged():
    token = CancellationToken()
    client = ApiClient(HttpConfig(), Provider(), cancellation=token)
    captured = []
    class OK:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {'body': {'content': []}, 'status': 200}
    def send(method, url, **kwargs):
        captured.append(kwargs['json'])
        return OK()
    client._local.session = SimpleNamespace(request=send)
    payload = {'period': '2026-09-01T00:00:00+03:00'}
    assert client.post_json('local', payload)['status'] == 200
    assert captured == [payload]
