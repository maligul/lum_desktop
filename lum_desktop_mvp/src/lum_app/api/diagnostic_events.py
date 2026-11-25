"""Small whitelist for opt-in, non-sensitive HTTP diagnostic events."""
from __future__ import annotations

from typing import Any

DIAGNOSTIC_FIELDS = (
    'dataset', 'source_id', 'page', 'auth_attempt', 'tgt_seconds',
    'http_seconds', 'json_seconds', 'validation_seconds',
    'response_elapsed_seconds', 'body_bytes', 'transport_retry_count',
    'status_code', 'result',
)


def safe_event(values: dict[str, Any]) -> dict[str, Any]:
    """Drop unapproved fields rather than serializing request/response objects."""
    return {name: values.get(name) for name in DIAGNOSTIC_FIELDS}
