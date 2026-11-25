"""Thread-safe cooperative stop signal; never interrupts in-flight I/O."""
from __future__ import annotations

import threading
from datetime import UTC, datetime


class CancellationRequested(Exception):
    """Not an HTTP or processing failure: the operator requested a stop."""


class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._mutex = threading.Lock()
        self._requested_at: str | None = None

    def request(self) -> None:
        with self._mutex:
            if not self._event.is_set():
                self._requested_at = datetime.now(UTC).isoformat()
                self._event.set()

    @property
    def requested(self) -> bool:
        return self._event.is_set()

    @property
    def requested_at(self) -> str | None:
        with self._mutex:
            return self._requested_at

    def raise_if_requested(self) -> None:
        if self._event.is_set():
            raise CancellationRequested('Kullanici durdurma istegi')
