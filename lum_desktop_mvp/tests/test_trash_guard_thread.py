from concurrent.futures import ThreadPoolExecutor
from threading import Event

from lum_app.lock_guard import guard_file


def test_same_process_threads_do_not_enter_shared_guard_simultaneously(tmp_path):
    entered_first = Event()
    release_first = Event()
    entered_second = Event()
    path = tmp_path / 'guard.lock'
    def first():
        with guard_file(path):
            entered_first.set()
            assert release_first.wait(2)
    def second():
        assert entered_first.wait(2)
        with guard_file(path):
            entered_second.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        task1 = pool.submit(first)
        task2 = pool.submit(second)
        assert entered_first.wait(2)
        assert not entered_second.wait(0.1), 'Second thread entered while first held the guard'
        release_first.set()
        task1.result(timeout=3)
        task2.result(timeout=3)
    assert entered_second.is_set()
