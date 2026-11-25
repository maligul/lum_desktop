"""Fail fast for obviously incompatible EPİAŞ CAS and EPYS environments."""
from __future__ import annotations

from urllib.parse import urlsplit

from lum_app.errors import ConfigurationError


def _official_env(url: str, *, cas: bool) -> str | None:
    host = (urlsplit(url).hostname or '').lower()
    if cas:
        return {
            'cas-qa.epias.com.tr': 'QA',
            'cas.epias.com.tr': 'PROD',
        }.get(host)
    return {
        'epys-qa.epias.com.tr': 'QA',
        'epys.epias.com.tr': 'PROD',
    }.get(host)


def validate_cas_service_environment(cas_url: str, service_url: str) -> None:
    """Recognized official hosts must match; custom gateways remain supported."""
    cas_env = _official_env(cas_url, cas=True)
    epys_env = _official_env(service_url, cas=False)
    if cas_env and epys_env and cas_env != epys_env:
        raise ConfigurationError(
            f'CAS ve EPYS ortamları farklı: CAS={cas_env}, EPYS={epys_env}. '
            'config.toml içinde [auth].cas_url ve [services] adreslerini aynı ortamdan seçin.'
        )
