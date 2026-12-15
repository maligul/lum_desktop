from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import time
from typing import TypeVar

from lum_app.etl.cancellation import CancellationToken

T = TypeVar("T")
R = TypeVar("R")


class AdaptiveConcurrency:
    """Throughput-seeking parallelism (v0.1.45).

    14.12 evidence: 91 % of screen-4 worker samples waited for EPYS; with ~5
    parallel requests the mean consumption latency grew only 13 % while
    throughput rose ~4.4x. So more parallelism usually pays - until EPYS
    saturates. The controller measures completions per second in large
    windows (latency is heavy-tailed: ~1 s typical, 12 s+ stalls, so small
    windows are noise) and alternately probes one ``step`` up and down:

    * up-probe kept only if throughput improves by more than ``gain``;
    * down-probe kept if throughput drops by less than ``gain / 2``
      (same speed with fewer requests is kinder to EPYS);
    * otherwise the previous level is restored and held for a few windows;
    * two throttling signals (429/5xx/timeout) in a window cut 30 % at once.

    Used only from the consuming thread (record/limit), so no locking.
    """

    def __init__(self, initial: int, *, minimum: int = 4, maximum: int = 30, step: int = 4,
                 min_window_seconds: float = 30.0, min_window_requests: int = 200,
                 gain: float = 0.10, hold_windows: int = 2, clock=time.monotonic) -> None:
        self.initial = max(1, int(initial))
        self.minimum = max(1, min(int(minimum), self.initial))
        self.maximum = max(self.initial, int(maximum))
        self.enabled = self.maximum > self.initial
        self.step = max(1, int(step))
        self.min_window_seconds = max(0.0, float(min_window_seconds))
        self.min_window_requests = max(1, int(min_window_requests))
        self.gain = gain
        self.hold_windows = hold_windows
        self.clock = clock
        self.limit = self.initial
        self._hold = 0
        self._probe: str | None = None          # 'up' / 'down' while a probe window runs
        self._next_direction = 'up'
        self._baseline: float | None = None     # throughput of the level before the probe
        self._throttles = 0
        self._reset_window()
        self.last_throughput: float | None = None
        self.last_latency: float | None = None
        self.peak_limit = self.limit
        self.changes = 0

    def _reset_window(self) -> None:
        self._count = 0
        self._latency_sum = 0.0
        self._window_start = self.clock()

    def window_size(self) -> int:
        return max(self.min_window_requests, 8 * self.limit)

    def _set_limit(self, value: int) -> None:
        value = max(self.minimum, min(self.maximum, int(value)))
        if value != self.limit:
            self.changes += 1
        self.limit = value
        self.peak_limit = max(self.peak_limit, value)

    def record(self, seconds: float, *, throttled: bool = False) -> None:
        self._count += 1
        self._latency_sum += max(0.0, float(seconds))
        if not self.enabled:
            if self._count >= self.window_size():
                self._close_window()
            return
        if throttled:
            self._throttles += 1
            if self._throttles >= 2:
                self._throttles = 0
                self._set_limit(int(self.limit * 0.7))
                self._hold = self.hold_windows
                self._probe = None
                self._baseline = None
                self._next_direction = 'up'
                self._reset_window()
                return
        if (self._count >= self.window_size()
                and self.clock() - self._window_start >= self.min_window_seconds):
            self._evaluate()

    def _close_window(self) -> float | None:
        elapsed = self.clock() - self._window_start
        throughput = self._count / elapsed if elapsed > 0 else None
        self.last_throughput = throughput
        self.last_latency = self._latency_sum / self._count if self._count else None
        self._throttles = 0
        self._reset_window()
        return throughput

    def _evaluate(self) -> None:
        throughput = self._close_window()
        if throughput is None:
            return
        if self._probe is not None:
            probe, baseline = self._probe, self._baseline
            self._probe = None
            if probe == 'up':
                keep = baseline is not None and throughput > baseline * (1 + self.gain)
                if keep:
                    self._baseline = throughput
                    self._next_direction = 'up'       # paid off: try further up next
                else:
                    self._set_limit(self.limit - self.step)
                    self._hold = self.hold_windows
                    self._next_direction = 'down'
                    self._baseline = None
            else:
                keep = baseline is not None and throughput >= baseline * (1 - self.gain / 2)
                if keep:
                    self._baseline = throughput
                    self._next_direction = 'down'     # same speed, fewer requests
                else:
                    self._set_limit(self.limit + self.step)
                    self._hold = self.hold_windows
                    self._next_direction = 'up'
                    self._baseline = None
            return
        if self._hold > 0:
            self._hold -= 1
            self._baseline = throughput
            return
        self._baseline = throughput
        direction = self._next_direction
        if direction == 'up' and self.limit >= self.maximum:
            direction = 'down'
        if direction == 'down' and self.limit <= self.minimum:
            direction = 'up' if self.limit < self.maximum else None
        if direction is None:
            return
        self._set_limit(self.limit + (self.step if direction == 'up' else -self.step))
        self._probe = direction
        # alternate so a level is re-checked from both sides over time
        self._next_direction = 'down' if direction == 'up' else 'up'

    def describe(self) -> str:
        parts = [f"paralel {self.limit}"]
        if self.last_latency is not None:
            parts.append(f"istek başına ort. {self.last_latency:.2f} sn")
        if self.last_throughput is not None:
            parts.append(f"{self.last_throughput:.1f} kaynak/sn")
        if self.enabled:
            parts.append(f"üst sınır {self.maximum}")
        return ", ".join(parts)


def bounded_parallel_map(
    function: Callable[[T], R],
    items: Iterable[T],
    *,
    max_workers: int,
    pending_factor: int = 3,
    cancellation: CancellationToken | None = None,
    on_idle: Callable[[], None] | None = None,
    idle_interval_seconds: float = 15.0,
    limiter: AdaptiveConcurrency | None = None,
) -> Iterator[tuple[T, Future[R]]]:
    """Tüm Future nesnelerini baştan üretmeden tamamlanan işleri döndürür.

    With ``limiter`` the number of submitted (= running) tasks follows
    ``limiter.limit``; nothing waits in the executor queue, so the measured
    parallelism is real.
    """

    iterator = iter(items)
    pending: dict[Future[R], T] = {}
    pool_size = max(max_workers, limiter.maximum) if limiter is not None else max_workers

    def capacity() -> int:
        if limiter is not None:
            return max(1, limiter.limit)
        return max(max_workers, max_workers * pending_factor)

    def fill(executor: ThreadPoolExecutor) -> None:
        while len(pending) < capacity() and not (cancellation and cancellation.requested):
            try:
                item = next(iterator)
            except StopIteration:
                return
            pending[executor.submit(function, item)] = item

    with ThreadPoolExecutor(max_workers=pool_size) as executor:
        fill(executor)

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
                fill(executor)
