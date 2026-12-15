from __future__ import annotations

import ssl
from pathlib import Path

import certifi
import pytest

from lum_app.config import load_config
from lum_app.errors import ConfigurationError

# certifi içinden gerçek bir sertifika: testte "kurumsal CA" yerine kullanılır.
_FIRST_PEM = Path(certifi.where()).read_text().split("-----END CERTIFICATE-----")[0]
SAMPLE_PEM = _FIRST_PEM[_FIRST_PEM.index("-----BEGIN"):] + "-----END CERTIFICATE-----\n"


def _write_config(tmp_path: Path, http_lines: str) -> Path:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f"[paths]\nlocal_cache_dir = '{(tmp_path / 'cache').as_posix()}'\n"
        f"[http]\n{http_lines}\n",
        encoding="utf-8",
    )
    return cfg


def test_extra_certs_are_appended_to_certifi(tmp_path: Path) -> None:
    (tmp_path / "root.pem").write_text(SAMPLE_PEM)
    (tmp_path / "vpn.cer").write_bytes(ssl.PEM_cert_to_DER_cert(SAMPLE_PEM))  # DER
    cfg = load_config(_write_config(tmp_path, "extra_ca_certs = ['root.pem', 'vpn.cer']"))

    bundle = Path(cfg.http.verify_value)
    text = bundle.read_text()
    assert text.startswith(Path(certifi.where()).read_text().rstrip()[:200])
    assert "# LUM extra CA: root.pem" in text and "# LUM extra CA: vpn.cer" in text
    ctx = ssl.create_default_context(cafile=str(bundle))  # paket geçerli olmalı
    assert ctx.cert_store_stats()["x509_ca"] > 100


def test_relative_ca_bundle_resolves_next_to_config(tmp_path: Path) -> None:
    (tmp_path / "trusted.pem").write_text(SAMPLE_PEM)
    cfg = load_config(_write_config(tmp_path, "ca_bundle = 'trusted.pem'"))
    assert Path(cfg.http.verify_value) == tmp_path / "trusted.pem"


def test_missing_extra_cert_gives_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="extra_ca_certs"):
        load_config(_write_config(tmp_path, "extra_ca_certs = ['yok.cer']"))


def test_no_tls_settings_keeps_default(tmp_path: Path) -> None:
    cfg = load_config(_write_config(tmp_path, ""))
    assert cfg.http.verify_value is True
