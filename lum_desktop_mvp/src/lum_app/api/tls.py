"""TLS yardımcıları.

Python 3.13+ ve urllib3 2.3+ sertifika zincirini RFC 5280 "katı" modunda
(VERIFY_X509_STRICT) doğrular. Bazı kurumsal VPN / SSL denetim cihazlarının
ürettiği sertifikalarda Authority Key Identifier uzantısı bulunmaz ve bağlantı
"Missing Authority Key Identifier" hatasıyla reddedilir. ``http.x509_strict =
false`` ayarı yalnızca bu katı kontrolleri kapatır; sertifika imzası, güvenilir
CA zinciri, süre ve alan adı kontrolleri AÇIK kalır (verify=False DEĞİLDİR).
"""
from __future__ import annotations

import ssl
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.ssl_ import create_urllib3_context


def relaxed_ssl_context() -> ssl.SSLContext:
    context = create_urllib3_context()
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


class TlsAdapter(HTTPAdapter):
    """HTTPAdapter; ``x509_strict=False`` ise katı X.509 kontrollerini kapatır."""

    def __init__(self, *args: Any, x509_strict: bool = True, **kwargs: Any) -> None:
        # HTTPAdapter.__init__ init_poolmanager'ı çağırır; önce ayarlanmalı.
        self._x509_strict = x509_strict
        super().__init__(*args, **kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):  # type: ignore[override]
        if not self._x509_strict:
            pool_kwargs["ssl_context"] = relaxed_ssl_context()
        return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)

    def proxy_manager_for(self, proxy, **proxy_kwargs):  # type: ignore[override]
        if not self._x509_strict:
            proxy_kwargs["ssl_context"] = relaxed_ssl_context()
        return super().proxy_manager_for(proxy, **proxy_kwargs)


def relaxed_session() -> requests.Session:
    session = requests.Session()
    adapter = TlsAdapter(x509_strict=False)
    session.mount("https://", adapter)
    return session
