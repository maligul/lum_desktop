"""Kurumsal VPN sertifikası (Authority Key Identifier'sız) ile gerçek TLS testi."""
from __future__ import annotations

import http.server
import os
import shutil
import ssl
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import requests

from lum_app.api.auth import Credentials, TgtProvider
from lum_app.api.tls import TlsAdapter
from lum_app.config import AuthConfig, HttpConfig

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl yok")


def _openssl(*args: str, cwd: Path) -> None:
    # Some Windows builds (e.g. Anaconda) look for openssl.cnf in a folder that
    # does not exist and stop before doing anything. Every setting the test
    # needs is passed on the command line, so an empty config file is enough.
    cnf = cwd / "openssl.cnf"
    cnf.touch(exist_ok=True)
    env = {**os.environ, "OPENSSL_CONF": str(cnf)}
    result = subprocess.run(["openssl", *args], cwd=cwd, env=env,
                            capture_output=True, text=True)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, result.args,
                                            result.stdout, result.stderr)


@pytest.fixture(scope="module")
def aki_less_server(tmp_path_factory):
    d = tmp_path_factory.mktemp("tls")
    try:
        _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key",
                 "-out", "ca.pem", "-days", "2", "-subj", "/CN=Kurum VPN CA",
                 "-addext", "basicConstraints=critical,CA:TRUE",
                 "-addext", "keyUsage=critical,keyCertSign,cRLSign", cwd=d)
        _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "leaf.key",
                 "-out", "leaf.csr", "-subj", "/CN=localhost", cwd=d)
    except subprocess.CalledProcessError as exc:
        pytest.skip(f"openssl test sertifikası üretemedi: {(exc.stderr or '').strip()[:300]}")
    (d / "ext.cnf").write_text(
        "subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\n"
        "authorityKeyIdentifier=none\nsubjectKeyIdentifier=none\n")
    try:
        _openssl("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                 "-CAcreateserial", "-out", "leaf.pem", "-days", "2",
                 "-extfile", "ext.cnf", cwd=d)
    except subprocess.CalledProcessError:
        pytest.skip("Bu openssl sürümü AKI'sız sertifika üretemiyor")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(201); self.end_headers(); self.wfile.write(b"TGT-123-abc")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("localhost", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "leaf.pem", d / "leaf.key")
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"https://localhost:{server.server_address[1]}", str(d / "ca.pem")
    server.shutdown()


def _session(strict: bool) -> requests.Session:
    s = requests.Session()
    s.mount("https://", TlsAdapter(x509_strict=strict))
    return s


@pytest.mark.skipif(sys.version_info < (3, 13), reason="Katı mod Python 3.13+")
def test_strict_mode_reproduces_missing_aki_error(aki_less_server):
    url, ca = aki_less_server
    with pytest.raises(requests.exceptions.SSLError, match="Authority Key Identifier"):
        _session(True).get(url, verify=ca, timeout=5)


def test_relaxed_mode_connects_with_verification(aki_less_server):
    url, ca = aki_less_server
    assert _session(False).get(url, verify=ca, timeout=5).text == "ok"


def test_relaxed_mode_still_rejects_untrusted_ca(aki_less_server):
    url, _ = aki_less_server
    with pytest.raises(requests.exceptions.SSLError):
        _session(False).get(url, timeout=5)  # yalnızca certifi: kurum CA'sı yok


def test_tgt_provider_uses_relaxed_mode(aki_less_server):
    url, ca = aki_less_server
    provider = TgtProvider(AuthConfig(cas_url=url), HttpConfig(ca_bundle=ca, x509_strict=False),
                           Credentials("u", "p"))
    assert provider.get().startswith("TGT-")
