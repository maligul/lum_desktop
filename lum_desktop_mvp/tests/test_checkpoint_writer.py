"""v0.1.44: checkpoint writes off the fetch thread + transient share retries."""
import threading
import time

import pytest

from lum_app.etl.checkpoint_writer import CheckpointWriter, retry_transient, is_transient_share_error
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout


def _store(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    return RunStore(layout, 'monthly_summary', '2026-11')


def _winerror(code):
    exc = OSError(22, 'Beklenmeyen ağ hatası')
    exc.winerror = code
    return exc


def test_writer_commits_in_order_off_the_calling_thread(tmp_path):
    store = _store(tmp_path)
    seen = []
    original = store.commit_batch

    def spy(*args, **kwargs):
        seen.append((threading.current_thread().name, kwargs['batch_name']))
        return original(*args, **kwargs)
    store.commit_batch = spy
    with CheckpointWriter(store, staging_dir=tmp_path / 'stage', queue_limit=2) as writer:
        for index in range(5):
            writer.submit({'production': [{'id': index}]},
                          [{'dataset': 'production', 'source_id': str(index),
                            'status': 'success', 'row_count': 1}], f'{index:08d}-x')
    assert [name for _, name in seen] == [f'{i:08d}-x' for i in range(5)]
    assert all(thread != threading.current_thread().name for thread, _ in seen)
    assert store.manifest['datasets']['production']['rows'] == 5
    assert writer.stats['rows'] == 5
    assert not list((tmp_path / 'stage').glob('lum-*')), 'local staging must be cleaned'


def test_submit_blocks_when_queue_is_full(tmp_path):
    store = _store(tmp_path)
    release = threading.Event()
    original = store.commit_batch

    def slow(*args, **kwargs):
        release.wait(5)
        return original(*args, **kwargs)
    store.commit_batch = slow
    writer = CheckpointWriter(store, staging_dir=None, queue_limit=1)
    writer.submit({'production': [{'id': 1}]}, [], 'a')
    started = time.monotonic()
    threading.Timer(0.3, release.set).start()
    writer.submit({'production': [{'id': 2}]}, [], 'b')
    assert time.monotonic() - started >= 0.25
    writer.close()
    assert writer.stats['wait_seconds'] >= 0.25


def test_writer_failure_surfaces_to_the_fetch_loop(tmp_path):
    store = _store(tmp_path)

    def broken(*args, **kwargs):
        raise PermissionError('ortak alan yazılamadı')
    store.commit_batch = broken
    writer = CheckpointWriter(store, staging_dir=None, queue_limit=1)
    writer.submit({'production': [{'id': 1}]}, [], 'a')
    with pytest.raises(PermissionError):
        writer.close()


def test_transient_share_errors_are_retried(monkeypatch):
    monkeypatch.setattr('lum_app.etl.checkpoint_writer.time.sleep', lambda s: None)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise _winerror(59)
        return 'ok'
    assert retry_transient(flaky, attempts=4) == 'ok'
    assert len(calls) == 3


def test_permanent_errors_are_not_retried(monkeypatch):
    monkeypatch.setattr('lum_app.etl.checkpoint_writer.time.sleep', lambda s: None)
    calls = []

    def denied():
        calls.append(1)
        raise PermissionError('erişim reddedildi')
    with pytest.raises(PermissionError):
        retry_transient(denied, attempts=4)
    assert len(calls) == 1
    assert is_transient_share_error(_winerror(64))
    assert not is_transient_share_error(_winerror(5))


def test_commit_batch_survives_one_network_blip(tmp_path, monkeypatch):
    monkeypatch.setattr('lum_app.etl.checkpoint_writer.time.sleep', lambda s: None)
    store = _store(tmp_path)
    import lum_app.etl.run_store as run_store_module
    original = run_store_module.atomic_write_json
    failures = {'left': 1}

    def blip(path, value):
        if path.name.endswith('.json') and '_batches' in str(path) and failures['left']:
            failures['left'] -= 1
            raise _winerror(59)
        return original(path, value)
    monkeypatch.setattr(run_store_module, 'atomic_write_json', blip)
    store.commit_batch({'production': [{'id': 1}]},
                       [{'dataset': 'production', 'source_id': '1', 'status': 'success', 'row_count': 1}],
                       batch_name='b1', staging_dir=tmp_path / 'stage')
    assert store.manifest['datasets']['production']['rows'] == 1
    assert failures['left'] == 0
