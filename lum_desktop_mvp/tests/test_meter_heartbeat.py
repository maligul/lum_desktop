"""Slow service requests must not leave the operator without progress context."""
from time import sleep

from lum_app.etl.concurrency import bounded_parallel_map


def test_parallel_fetch_emits_idle_progress_when_all_workers_are_waiting():
    idle = []

    def fetch(item):
        sleep(0.06)
        return item * 2

    result = [future.result() for _item, future in bounded_parallel_map(
        fetch, [1, 2], max_workers=2, pending_factor=1,
        on_idle=lambda: idle.append('waiting'), idle_interval_seconds=0.01,
    )]
    assert sorted(result) == [2, 4]
    assert idle, 'A slow service must emit idle progress before the first result'


def test_fast_parallel_fetch_has_no_dependence_on_heartbeat():
    assert sorted(future.result() for _, future in bounded_parallel_map(
        lambda item: item + 1, [1, 2, 3], max_workers=2,
    )) == [2, 3, 4]
