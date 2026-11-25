"""CAS form/TGT contract: no live credentials, no calls to EPYS."""
from datetime import timedelta

import pytest

from lum_app.api.auth import Credentials, TgtProvider
from lum_app.config import AuthConfig, HttpConfig
from lum_app.errors import ApiError


class DummyResponse:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        return None


def test_tgt_uses_form_post_and_independent_60_second_timeout(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return DummyResponse('  TGT-valid-ticket  \n')

    monkeypatch.setattr('lum_app.api.auth.requests.post', fake_post)
    auth = AuthConfig(cas_url='https://cas-qa.epias.com.tr/cas')
    http = HttpConfig(read_timeout_seconds=180, connect_timeout_seconds=15)
    provider = TgtProvider(auth, http, Credentials('test-user', 'test-password'))
    assert provider.get() == 'TGT-valid-ticket'
    assert len(calls) == 1
    url, kwargs = calls[0]
    assert url == 'https://cas-qa.epias.com.tr/cas/v1/tickets'
    assert kwargs['headers'] == {
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept': 'text/plain',
    }
    assert kwargs['data'] == {'username': 'test-user', 'password': 'test-password'}
    assert kwargs['timeout'] == 60
    assert 'json' not in kwargs
    assert provider.get() == 'TGT-valid-ticket'
    assert len(calls) == 1


@pytest.mark.parametrize('reply', ['', '<html>login</html>', '{"ticket":"TGT"}', 'not-a-TGT'])
def test_invalid_cas_reply_is_rejected_and_not_cached(monkeypatch, reply):
    responses = [DummyResponse(reply), DummyResponse('TGT-okay')]
    calls = []

    def fake_post(*args, **kwargs):
        calls.append(1)
        return responses.pop(0)

    monkeypatch.setattr('lum_app.api.auth.requests.post', fake_post)
    provider = TgtProvider(
        AuthConfig(cas_url='https://cas-qa.epias.com.tr/cas'),
        HttpConfig(), Credentials('x', 'secret'),
    )
    with pytest.raises(ApiError, match='TGT'):
        provider.get()
    assert provider.get() == 'TGT-okay'
    assert len(calls) == 2


def test_ssl_verification_settings_are_preserved_for_cas(monkeypatch):
    received = []

    def fake_post(*args, **kwargs):
        received.append(kwargs)
        return DummyResponse('TGT-good')

    monkeypatch.setattr('lum_app.api.auth.requests.post', fake_post)
    provider = TgtProvider(
        AuthConfig(cas_url='https://cas.example/cas'),
        HttpConfig(ca_bundle='trusted.pem'), Credentials('user', 'pw'),
    )
    assert provider.get() == 'TGT-good'
    assert received[0]['verify'] == 'trusted.pem'
