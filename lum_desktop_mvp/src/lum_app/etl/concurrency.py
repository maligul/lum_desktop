from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import TypeVar

from lum_app.etl.cancellation import CancellationToken

T = TypeVar("T")
R = TypeVar("R")


def bounded_parallel_map(
    function: Callable[[T], R],
    items: Iterable[T],
    *,
    max_workers: int,
    pending_factor: int = 3,
    cancellation: CancellationToken | None = None,
    on_idle: Callable[[], None] | None = None,
    idle_interval_seconds: float = 15.0,
) -> Iterator[tuple[T, Future[R]]]:
    """Tüm Future nesnelerini baştan üretmeden tamamlanan işleri döndürür."""

    iterator = iter(items)
    pending: dict[Future[R], T] = {}
    limit = max(max_workers, max_workers * pending_factor)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        while len(pending) < limit and not (cancellation and cancellation.requested):
            try:
                item = next(iterator)
            except StopIteration:
                break
            pending[executor.submit(function, item)] = item

        while pending:
            completed, _ = wait(
                pending, return_when=FIRST_COMPLETED,
                timeout=max(0.001, idle_interval_seconds) if on_idle is not None else None,
            )
            if not completed:
                if on_idle is not None:
                    on_idle()
                continue
            for future in completed:
                item = pending.pop(future)
                yield item, future
                if cancellation and cancellation.requested:
                    continue
                try:
                    next_item = next(iterator)
                except StopIteration:
                    continue
                pending[executor.submit(function, next_item)] = next_item
