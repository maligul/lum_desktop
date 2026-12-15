"""Outcome statuses shared by the ETL pipelines (v0.1.45)."""
from __future__ import annotations

from collections.abc import Iterable
import re

# A source with one of these statuses is done: not retried by "missing" or resume.
COMPLETED_STATUSES = frozenset({"success", "empty", "skipped", "not_found"})
ERROR_KIND_NOT_FOUND = "veri_yok"
ERROR_KIND_ERROR = "hata"

_ERROR_CODE = re.compile(r'"errorCode"\s*:\s*"([^"]+)"')


def classify_error(message: str, not_found_codes: Iterable[str]) -> str:
    """'not_found' only when every EPYS errorCode in the answer means 'no data'."""
    codes = set(_ERROR_CODE.findall(str(message)))
    allowed = {str(code).strip() for code in not_found_codes if str(code).strip()}
    if codes and allowed and codes <= allowed:
        return "not_found"
    return "error"


def error_kind(status: str) -> str:
    return ERROR_KIND_NOT_FOUND if status == "not_found" else ERROR_KIND_ERROR


_THROTTLING = ("HTTP 429", "HTTP 503", "HTTP 502", "HTTP 504", "Too Many Requests",
               "Read timed out", "timed out", "Max retries exceeded")


def is_throttling_error(message: str) -> bool:
    """Signals that the server is overloaded; adaptive parallelism backs off."""
    text = str(message)
    return any(marker.lower() in text.lower() for marker in _THROTTLING)


def is_timeout_error(message: str) -> bool:
    text = str(message).lower()
    return "read timed out" in text or "readtimeout" in text
