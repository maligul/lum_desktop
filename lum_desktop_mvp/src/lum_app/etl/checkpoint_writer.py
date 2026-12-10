"""Background checkpoint writer shared by the ETL pipelines (v0.1.44).

Thread dumps from the live share showed screen 1 spending ~75 % of its detail
phase inside ``commit_batch`` (closing Parquet/JSON files on the SMB share)
while every HTTP worker sat idle. ``CheckpointWriter`` moves those writes to a
single ordered background thread with a bounded queue, so requests continue
while the previous checkpoint is written. A bounded queue keeps RAM in check.

``retry_transient`` retries the idempotent temp-file + replace operations on
the share when Windows reports a transient network error (e.g. WinError 59,
which aborted a whole monthly run on 08.12).
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
import errno
import os
from pathlib import Path
import tempfile
import time
from time import perf_counter
from typing import Any, TypeVar

T = TypeVar('T')

# Windows network errors that are worth a short retry; never access denied (5)
# or disk full (112).
TRANSIENT_WINERRORS = frozenset({
    53,    # network path not found
    59,    # unexpected network error
    64,    # network name no longer available
    67,    # network name cannot be found
    121,   # semaphore timeout (SMB stall)
    1231,  # network location unreachable
    1236,  # connection aborted by local system
    1240,  # connection was aborted
    233,   # no process on the other end of the pipe
})
TRANSIENT_ERRNOS = frozenset({errno.ETIMEDOUT, errno.ECONNRESET, errno.EHOSTUNREACH,
                              errno.ENETUNREACH, errno.ECONNABORTED})


def is_transient_share_error(exc: BaseException) -> bool:
    if isinstance(exc, (PermissionError, FileExistsError, IsADirectoryError)):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, OSError):
        if getattr(exc, 'winerror', None) in TRANSIENT_WINERRORS:
            return True
        return exc.errno in TRANSIENT_ERRNOS
    return False


def retry_transient(operation: Callable[[], T], *, attempts: int = 4,
                    first_delay: float = 2.0) -> T:
    """Run an idempotent share operation, retrying transient network errors."""
    delay = first_delay
    for attempt in range(1, max(1, attempts) + 1):
        try:
            return operation()
        except OSError as exc:
            if attempt >= attempts or not is_transient_share_error(exc):
                raise
            time.sleep(delay)
            delay = min(delay * 2, 30.0)
    raise AssertionError('unreachable')


def staging_dir_for(config) -> Path | None:
    """Local folder for preparing Parquet before the copy to the share."""
    if not config.etl.hourly_local_staging:
        return None
    return Path(config.etl.hourly_staging_dir or str(
        Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'LUM' / 'staging'))


class CheckpointWriter:
    """Single ordered writer thread for ``RunStore.commit_batch``.

    The fetch loop calls :meth:`submit`; it only blocks when ``queue_limit``
    checkpoints are already waiting. A failed write is re-raised on the next
    ``submit`` or on :meth:`close`, so the run still fails loudly.
    """

    def __init__(self, store, *, staging_dir: Path | None, queue_limit: int = 2,
                 name: str = 'lum-writer') -> None:
        self.store = store
        self.staging_dir = staging_dir
        self.queue_limit = max(1, int(queue_limit))
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)
        self._futures: deque[Future[dict[str, Any]]] = deque()
        self._closed = False
        self.stats: dict[str, float] = {
            'rows': 0, 'batches': 0, 'seconds': 0.0, 'wait_seconds': 0.0,
            'parquet_seconds': 0.0, 'copy_seconds': 0.0, 'manifest_seconds': 0.0,
        }

    def __enter__(self) -> CheckpointWriter:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.close()
        else:
            # Keep the original error; still wait so no write races finish().
            try:
                self.close()
            except Exception:
                pass

    @property
    def pending(self) -> int:
        return len(self._futures)

    def _write(self, datasets, outcomes, batch_name) -> dict[str, Any]:
        started = perf_counter()
        timings: dict[str, float] = {}
        self.store.commit_batch(datasets, outcomes, batch_name=batch_name,
                                staging_dir=self.staging_dir, timings=timings)
        return {'seconds': perf_counter() - started, 'timings': timings,
                'rows': sum(len(rows) for rows in datasets.values())}

    def _retire_one(self) -> None:
        result = self._futures.popleft().result()
        self.stats['rows'] += result['rows']
        self.stats['batches'] += 1
        self.stats['seconds'] += result['seconds']
        for key in ('parquet_seconds', 'copy_seconds', 'manifest_seconds'):
            self.stats[key] += result['timings'].get(key, 0.0)

    def _retire_finished(self) -> None:
        while self._futures and self._futures[0].done():
            self._retire_one()

    def submit(self, datasets: dict[str, list[dict[str, Any]]],
               outcomes: list[dict[str, Any]], batch_name: str) -> None:
        if self._closed:
            raise RuntimeError('CheckpointWriter kapatıldı')
        self._retire_finished()
        while len(self._futures) >= self.queue_limit:
            started = perf_counter()
            self._retire_one()
            self.stats['wait_seconds'] += perf_counter() - started
        self._futures.append(self._executor.submit(self._write, datasets, outcomes, batch_name))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            while self._futures:
                self._retire_one()
        finally:
            for future in self._futures:
                future.cancel()
            self._futures.clear()
            self._executor.shutdown(wait=True)

    def describe(self) -> str:
        stats = self.stats
        return (f"Yazıcı: {int(stats['rows']):,} satır, {int(stats['batches'])} checkpoint; "
                f"toplam {stats['seconds']:.1f} sn (yerel Parquet {stats['parquet_seconds']:.1f}, "
                f"ortak alana kopya {stats['copy_seconds']:.1f}, manifest "
                f"{stats['manifest_seconds']:.1f}); kuyruk bekleme {stats['wait_seconds']:.1f} sn.")
