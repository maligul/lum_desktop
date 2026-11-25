from lum_app.etl.concurrency import bounded_parallel_map
from lum_app.etl.cancellation import CancellationToken


def test_scheduler_does_not_submit_after_token_requested_but_drains_inflight():
    token = CancellationToken()
    done = []
    def work(x):
        done.append(x)
        return x
    outputs = []
    for item, future in bounded_parallel_map(work, range(10), max_workers=1,
                                             pending_factor=1, cancellation=token):
        outputs.append((item, future.result()))
        token.request()
    assert outputs == [(0, 0)]
    assert done == [0]
