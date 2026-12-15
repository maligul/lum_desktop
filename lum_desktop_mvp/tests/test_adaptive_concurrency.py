"""v0.1.45: throughput-seeking parallelism for screen 4 (EPYS latency bound)."""
import threading
import time

from lum_app.etl.concurrency import AdaptiveConcurrency, bounded_parallel_map


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _feed(limiter, clock, latency_for, windows=1, throttled=False):
    """Simulate completions: N parallel requests each taking latency_for(N)."""
    for _ in range(windows):
        n = limiter.limit
        latency = latency_for(n)
        count = limiter.window_size()
        # throughput = n / latency
        for _ in range(count):
            clock.now += latency / n
            limiter.record(latency, throttled=throttled)


def test_grows_while_server_is_not_saturated():
    clock = Clock()
    limiter = AdaptiveConcurrency(initial=10, minimum=4, maximum=30, step=4,
                                  min_window_seconds=0, clock=clock)
    _feed(limiter, clock, lambda n: 1.5, windows=12)       # latency flat -> more is better
    assert limiter.limit == 30


def test_backs_off_when_more_parallelism_stops_paying():
    clock = Clock()
    limiter = AdaptiveConcurrency(initial=10, minimum=4, maximum=40, step=4,
                                  min_window_seconds=0, clock=clock)
    # Server saturates at 16 parallel: beyond that latency grows linearly.
    _feed(limiter, clock, lambda n: 1.0 if n <= 16 else n / 16, windows=20)
    assert 12 <= limiter.limit <= 20


def test_throttling_cuts_parallelism_immediately():
    clock = Clock()
    limiter = AdaptiveConcurrency(initial=20, minimum=4, maximum=30, step=4,
                                  min_window_seconds=0, clock=clock)
    limiter.record(1.0, throttled=True)
    limiter.record(1.0, throttled=True)
    assert limiter.limit == 14
    for _ in range(10):
        limiter.record(1.0, throttled=True)
    assert limiter.limit >= 4


def test_disabled_when_maximum_not_above_initial():
    limiter = AdaptiveConcurrency(initial=10, minimum=4, maximum=10)
    for _ in range(500):
        limiter.record(0.1)
    assert limiter.limit == 10
    assert 'paralel 10' in limiter.describe()


def test_bounded_map_never_exceeds_the_limiter():
    limiter = AdaptiveConcurrency(initial=3, minimum=1, maximum=3)
    active = 0
    peak = 0
    lock = threading.Lock()

    def work(item):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.01)
        with lock:
            active -= 1
        return item

    results = sorted(f.result() for _, f in bounded_parallel_map(
        work, range(40), max_workers=8, pending_factor=10, limiter=limiter))
    assert results == list(range(40))
    assert peak <= 3
