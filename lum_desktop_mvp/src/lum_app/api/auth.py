from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import requests

from lum_app.config import AuthConfig, HttpConfig
from lum_app.errors import ApiError


@dataclass(frozen=True, slots=True)
class Credentials:
    username: str
    password: str

    def validate(self) -> None:
        if not self.username or not self.password:
            raise ApiError("EPYS kullanıcı adı ve parola boş olamaz.")


class TgtProvider:
    """TGT'yi bellekte tutar ve 40. dakikada güvenli biçimde yeniler."""

    def __init__(
        self,
        auth: AuthConfig,
        http: HttpConfig,
        credentials: Credentials,
    ) -> None:
        self.auth = auth
        self.http = http
        self.credentials = credentials
        self._token: str | None = None
        self._refresh_at: datetime | None = None
        self._expires_at: datetime | None = None
        self._lock = threading.Lock()

    @property
    def expires_at(self) -> datetime | None:
        return self._expires_at

    def invalidate(self) -> None:
        with self._lock:
            self._token = None
            self._refresh_at = None
            self._expires_at = None

    def get(self, force_refresh: bool = False) -> str:
        now = datetime.now(UTC)
        if not force_refresh and self._token and self._refresh_at and now < self._refresh_at:
            return self._token
        with self._lock:
            now = datetime.now(UTC)
            if not force_refresh and self._token and self._refresh_at and now < self._refresh_at:
                return self._token
            return self._request_new_token(now)

    def _request_new_token(self, now: datetime) -> str:
        self.credentials.validate()
        url = f"{self.auth.cas_url.rstrip('/')}/{self.auth.ticket_path.lstrip('/')}"
        if self.http.x509_strict:
            post = requests.post
        else:
            from lum_app.api.tls import relaxed_session

            post = relaxed_session().post
        try:
            response = post(
                url,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "text/plain",
                },
                data={
                    "username": self.credentials.username,
                    "password": self.credentials.password,
                },
                timeout=self.auth.tgt_timeout_seconds,
                verify=self.http.verify_value,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise ApiError(f"TGT alınamadı: {exc}") from exc
        token = response.text.strip()
        if not token.startswith("TGT-") or len(token) <= len("TGT-"):
            raise ApiError("CAS servisi geçerli bir TGT döndürmedi (TGT- biçimi bekleniyor).")
        self._token = token
        self._refresh_at = now + timedelta(minutes=self.auth.token_refresh_minutes)
        self._expires_at = now + timedelta(minutes=self.auth.token_valid_minutes)
        return token
