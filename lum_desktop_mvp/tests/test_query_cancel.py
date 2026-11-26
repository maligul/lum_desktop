"""v0.1.36 P2b: a running DISTINCT suggestion query can be interrupted."""
from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip('duckdb')
from lum_app.errors import QueryCancelledError  # noqa: E402
from lum_app.storage.query import QueryCancel, QueryEngine  # noqa: E402

HEAVY = "SELECT md5(CAST(range AS VARCHAR)) AS v FROM range(80000000)"


def test_normal_call_unchanged():
    engine = QueryEngine(threads=2)
    values = engine.distinct_values("SELECT * FROM (VALUES (2),(1),(2)) t(a)", 'a',
                                    cancel=QueryCancel())
    assert values == (1, 2)


def test_pre_cancelled_handle_never_queries(monkeypatch):
    engine = QueryEngine(threads=2)
    cancel = QueryCancel()
    cancel.cancel()
    engine.columns("SELECT 1 AS a")  # schema cache, as after filter columns load
    monkeypatch.setattr(engine, 'connect', lambda: pytest.fail('must not connect'))
    with pytest.raises(QueryCancelledError):
        engine.distinct_values("SELECT 1 AS a", 'a', cancel=cancel)


def test_cancel_from_other_thread_interrupts_heavy_query():
    engine = QueryEngine(threads=2)
    engine.columns(HEAVY)
    cancel = QueryCancel()
    timer = threading.Timer(0.3, cancel.cancel)
    timer.start()
    start = time.perf_counter()
    with pytest.raises(QueryCancelledError):
        engine.distinct_values(HEAVY, 'v', search='ab', cancel=cancel)
    assert time.perf_counter() - start < 3.0
    assert cancel.cancelled
