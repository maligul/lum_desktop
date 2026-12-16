from __future__ import annotations

import copy
import json
import threading
from contextlib import contextmanager
from collections.abc import Callable
from time import perf_counter
from collections.abc import Iterator
from typing import Any

import requests
from urllib3.util.retry import Retry

from lum_app.api.auth import TgtProvider
from lum_app.api.diagnostic_events import safe_event
from lum_app.api.tls import TlsAdapter
from lum_app.config import HttpConfig
from lum_app.errors import ApiError
from lum_app.etl.cancellation import CancellationToken


class CappedRetry(Retry):
    """Retry that never sleeps longer than ``retry_after_cap`` for Retry-After."""

    retry_after_cap: float = 60.0

    def new(self, **kw):  # type: ignore[override]
        retry = super().new(**kw)
        retry.retry_after_cap = self.retry_after_cap
        return retry

    def parse_retry_after(self, retry_after: str) -> float:
        return min(float(super().parse_retry_after(retry_after)), float(self.retry_after_cap))


class ApiClient:
    """Thread başına Session, bağlantı havuzu, retry ve TGT yenileme sağlar."""

    def __init__(self, http: HttpConfig, tgt_provider: TgtProvider, *,
                 diagnostic_sink: Callable[[dict[str, Any]], None] | None = None,
                 cancellation: CancellationToken | None = None) -> None:
        self.http = http
        self._cancellation = cancellation
        self.tgt_provider = tgt_provider
        self._local = threading.local()
        self._diagnostic_sink = diagnostic_sink
        self.diagnostic_lost_count = 0
        self._diagnostic_lock = threading.Lock()

    @contextmanager
    def diagnostic_context(self, *, dataset: str, source_id: str,
                           page: int | None = None):
        """Scope request tracing to this worker only, supporting nested calls."""
        previous = getattr(self._local, 'diagnostic_context', None)
        self._local.diagnostic_context = {
            'dataset': str(dataset), 'source_id': str(source_id), 'page': page,
        }
        try:
            yield
        finally:
            self._local.diagnostic_context = previous

    def _emit_diagnostic(self, values: dict[str, Any]) -> None:
        if self._diagnostic_sink is None:
            return
        try:
            self._diagnostic_sink(safe_event(values))
        except Exception:
            with self._diagnostic_lock:
                self.diagnostic_lost_count += 1

    def _new_session(self) -> requests.Session:
        retries = max(0, self.http.max_attempts - 1)
        retry = CappedRetry(
            total=retries,
            connect=retries,
            read=max(0, min(retries, self.http.read_attempts - 1)),
            status=retries,
            backoff_factor=self.http.backoff_factor,
            backoff_max=max(1, self.http.retry_after_max_seconds),
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"POST", "GET"}),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        retry.retry_after_cap = max(1, self.http.retry_after_max_seconds)
        adapter = TlsAdapter(
            x509_strict=self.http.x509_strict,
            max_retries=retry,
            pool_connections=self.http.pool_connections,
            pool_maxsize=self.http.pool_maxsize,
            pool_block=True,
        )
        session = requests.Session()
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._new_session()
            self._local.session = session
        return session

    @contextmanager
    def read_timeout(self, seconds: float | None):
        """Per-thread read timeout for the requests made inside the block (v0.1.45).

        Screen 4 uses a short timeout so a stalled EPYS request does not hold a
        worker for minutes; the source is retried later with the normal one.
        """
        previous = getattr(self._local, 'read_timeout', None)
        self._local.read_timeout = seconds
        try:
            yield
        finally:
            self._local.read_timeout = previous

    def _read_timeout(self) -> float:
        return getattr(self._local, 'read_timeout', None) or self.http.read_timeout_seconds

    def post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request_json("POST", url, payload)

    @staticmethod
    def _http_error_detail(response: requests.Response) -> str:
        """Keep EPYS validation details when requests raises for HTTP 4xx/5xx."""
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            details = {
                key: body[key]
                for key in ("status", "correlationId", "errors", "error", "message")
                if body.get(key) is not None
            }
            nested = body.get("body")
            if isinstance(nested, dict):
                for key in ("errors", "error", "message"):
                    if nested.get(key) is not None:
                        details[f"body.{key}"] = nested[key]
            if details:
                return json.dumps(details, ensure_ascii=False, default=str)[:1500]
        # Some gateways return plain text without a usable HTTP reason phrase.
        return response.text.strip().replace("\n", " ")[:500]

    def request_json(self, method: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self._diagnostic_sink is not None and getattr(self._local, 'diagnostic_context', None) is not None:
            return self._traced_request_json(method, url, payload)
        return self._plain_request_json(method, url, payload)

    def _check_cancellation(self) -> None:
        token = getattr(self, '_cancellation', None)
        if token is not None:
            token.raise_if_requested()

    def _plain_request_json(self, method: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not url:
            raise ApiError("Webservis adresi config.toml içinde tanımlanmamış.")
        last_response: requests.Response | None = None
        for auth_attempt in range(2):
            self._check_cancellation()
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "TGT": self.tgt_provider.get(force_refresh=auth_attempt == 1),
            }
            try:
                self._check_cancellation()
                response = self._session().request(
                    method, url,
                    headers=headers,
                    json=payload,
                    timeout=(
                        self.http.connect_timeout_seconds,
                        self._read_timeout(),
                    ),
                    verify=self.http.verify_value,
                )
                last_response = response
                if response.status_code in (401, 403) and auth_attempt == 0:
                    self.tgt_provider.invalidate()
                    continue
                response.raise_for_status()
            except requests.HTTPError as exc:
                detail = self._http_error_detail(response)
                suffix = f"; servis yanıtı: {detail}" if detail else ""
                raise ApiError(f"Webservis isteği başarısız: HTTP {response.status_code}"
                               f" ({method.upper()} {url}){suffix}") from exc
            except requests.RequestException as exc:
                raise ApiError(f"Webservis isteği başarısız: {exc}") from exc
            try:
                body = response.json()
            except ValueError as exc:
                snippet = response.text[:300].replace("\n", " ")
                raise ApiError(f"Webservis JSON döndürmedi: {snippet}") from exc
            if not isinstance(body, dict):
                raise ApiError(f"Beklenmeyen servis yanıtı: {type(body).__name__}")
            self._validate_service_status(body)
            return body
        status = last_response.status_code if last_response is not None else "?"
        raise ApiError(f"TGT yenilendiği halde yetkilendirme başarısız (HTTP {status}).")

    def _traced_request_json(self, method: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Same control flow as the plain path, with per-auth-attempt timings."""
        if not url:
            raise ApiError("Webservis adresi config.toml içinde tanımlanmamış.")
        last_response: requests.Response | None = None
        for auth_attempt in range(2):
            self._check_cancellation()
            context = self._local.diagnostic_context
            event: dict[str, Any] = {
                **context, 'auth_attempt': auth_attempt + 1,
                'tgt_seconds': 0.0, 'http_seconds': 0.0,
                'json_seconds': 0.0, 'validation_seconds': 0.0,
                'response_elapsed_seconds': None, 'body_bytes': None,
                'transport_retry_count': None, 'status_code': None,
                'result': 'error',
            }
            try:
                started = perf_counter()
                try:
                    ticket = self.tgt_provider.get(force_refresh=auth_attempt == 1)
                finally:
                    event['tgt_seconds'] = round(perf_counter() - started, 6)
                headers = {
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "TGT": ticket,
                }
                started = perf_counter()
                try:
                    self._check_cancellation()
                    response = self._session().request(
                        method, url, headers=headers, json=payload,
                        timeout=(self.http.connect_timeout_seconds, self._read_timeout()),
                        verify=self.http.verify_value,
                    )
                except requests.RequestException as exc:
                    raise ApiError(f"Webservis isteği başarısız: {exc}") from exc
                finally:
                    event['http_seconds'] = round(perf_counter() - started, 6)
                last_response = response
                event['status_code'] = response.status_code
                try:
                    event['response_elapsed_seconds'] = round(response.elapsed.total_seconds(), 6)
                except (AttributeError, TypeError, ValueError, OverflowError):
                    pass
                try:
                    event['body_bytes'] = len(response.content)
                except (AttributeError, TypeError, ValueError, requests.RequestException):
                    pass
                retries = getattr(getattr(getattr(response, 'raw', None), 'retries', None), 'history', None)
                if retries is not None:
                    event['transport_retry_count'] = len(retries)
                if response.status_code in (401, 403) and auth_attempt == 0:
                    self.tgt_provider.invalidate()
                    event['result'] = 'auth_refresh'
                    continue
                try:
                    response.raise_for_status()
                except requests.HTTPError as exc:
                    detail = self._http_error_detail(response)
                    suffix = f"; servis yanıtı: {detail}" if detail else ""
                    raise ApiError(f"Webservis isteği başarısız: HTTP {response.status_code}"
                                   f" ({method.upper()} {url}){suffix}") from exc
                started = perf_counter()
                try:
                    body = response.json()
                except ValueError as exc:
                    snippet = response.text[:300].replace("\n", " ")
                    raise ApiError(f"Webservis JSON döndürmedi: {snippet}") from exc
                finally:
                    event['json_seconds'] = round(perf_counter() - started, 6)
                if not isinstance(body, dict):
                    raise ApiError(f"Beklenmeyen servis yanıtı: {type(body).__name__}")
                started = perf_counter()
                try:
                    self._validate_service_status(body)
                finally:
                    event['validation_seconds'] = round(perf_counter() - started, 6)
                event['result'] = 'success'
                return body
            finally:
                self._emit_diagnostic(event)
        status = last_response.status_code if last_response is not None else "?"
        raise ApiError(f"TGT yenilendiği halde yetkilendirme başarısız (HTTP {status}).")

    @staticmethod
    def _validate_service_status(response_json: dict[str, Any]) -> None:
        status = response_json.get("status")
        if status is None:
            return
        normalized = str(status).strip()
        if normalized == "200" or normalized.startswith("200 ") or normalized == "200 OK":
            return
        correlation = response_json.get("correlationId")
        errors = response_json.get("errors")
        detail = json.dumps(errors, ensure_ascii=False, default=str)[:1000]
        raise ApiError(
            f"Servis hata döndürdü: status={status}, correlationId={correlation}, errors={detail}"
        )

    @staticmethod
    def _content(response_json: dict[str, Any]) -> Any:
        try:
            return response_json["body"]["content"]
        except (KeyError, TypeError) as exc:
            raise ApiError("Yanıtta body.content alanı bulunamadı.") from exc

    def post_items(self, url: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        content = self._content(self.post_json(url, payload))
        if isinstance(content, dict):
            items = content.get("items", [])
        else:
            items = content
        if items is None:
            return []
        if isinstance(items, dict):
            return [items]
        if not isinstance(items, list):
            raise ApiError("body.content.items liste değil.")
        return [item if isinstance(item, dict) else {"raw_result": item} for item in items]

    def post_all_pages(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        page_size: int,
        max_pages: int = 10000,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for _page_number, items, _total_pages in self.iter_pages(
            url, payload, page_size=page_size, max_pages=max_pages
        ):
            results.extend(items)
        return results

    def iter_pages(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        page_size: int,
        max_pages: int = 10000,
        method: str = "POST",
    ) -> Iterator[tuple[int, list[dict[str, Any]], int | None]]:
        """Sayfaları bellekte biriktirmeden tek tek döndürür."""

        request_payload = copy.deepcopy(payload)
        page = request_payload.setdefault("page", {})
        page["number"] = int(page.get("number", 1))
        page["size"] = page_size
        previous_signature: str | None = None

        for _ in range(max_pages):
            self._check_cancellation()
            response_json = (self.post_json(url, request_payload) if method == "POST"
                             else self.request_json(method, url, request_payload))
            content = self._content(response_json)
            if isinstance(content, dict):
                if "items" not in content:
                    raise ApiError(
                        "Yanıt şeması beklenenden farklı: body.content.items yok. "
                        f"Mevcut alanlar: {', '.join(content.keys())}. Boş veri sayılmadı."
                    )
                raw_items = content.get("items", [])
                total_pages = content.get("totalPages")
            else:
                raw_items = content
                total_pages = None
            if raw_items is None:
                raw_items = []
            if isinstance(raw_items, dict):
                raw_items = [raw_items]
            if not isinstance(raw_items, list):
                raise ApiError("Sayfalı yanıtta items liste değil.")
            items = [item if isinstance(item, dict) else {"raw_result": item} for item in raw_items]
            current_number = int(page["number"])
            parsed_total_pages = int(total_pages) if total_pages is not None else None
            yield current_number, items, parsed_total_pages

            if not items:
                break
            if total_pages is None and len(items) < page_size:
                break
            if total_pages is not None and current_number >= int(total_pages):
                break
            signature = json.dumps(
                [items[0], items[-1], len(items)], ensure_ascii=False, sort_keys=True, default=str
            )
            if signature == previous_signature:
                raise ApiError("Servis aynı sayfayı tekrar döndürdü; sonsuz döngü önlendi.")
            previous_signature = signature
            page["number"] = current_number + 1
        else:
            raise ApiError(f"Sayfalama güvenlik sınırını aştı ({max_pages} sayfa).")
