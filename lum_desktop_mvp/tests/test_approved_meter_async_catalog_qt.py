"""Real Qt/Parquet regression for the 17 Nov SMB catalog stalls."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
pa = pytest.importorskip('pyarrow')
import pyarrow.parquet as pq
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.desktop.screens.approved_meter import ApprovedMeterPage


def wait_until(predicate, timeout=5):
    end = time.monotonic() + timeout
    app = QApplication.instance()
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(.005)
    assert predicate(), 'Qt operation did not complete'


def add_run(layout, period, suffix):
    run_id = f'r-20261117T120000-{suffix}'
    datasets = {}
    for dataset in ('approved_meter', 'approved_meter_normalized'):
        rel = f'data/approved_meter/period={period}/run_id={run_id}/{dataset}/p.parquet'
        path = layout.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({'meterId': [1], 'period': [period]}), path)
        datasets[dataset] = {'rows': 1, 'files': [rel]}
    layout.run_manifest_path(run_id).write_text(json.dumps({
        'run_id': run_id, 'group': 'approved_meter', 'period': period,
        'status': 'success', 'extracted_at': '2026-11-17T12:00:00+03:00',
        'datasets': datasets,
    }), encoding='utf-8')
    return run_id


@pytest.fixture
def context(tmp_path):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    layout = RootLayout(config.common_root)
    layout.ensure()
    add_run(layout, '2026-10', 'aaaaaaaa')
    add_run(layout, '2026-09', 'bbbbbbbb')
    yield app, config, layout
    app.processEvents()


def dispose(page):
    page.schema_timer.stop()
    page.thread_pool.waitForDone(5000)
    QApplication.instance().processEvents()
    page.schema_timer.stop()
    page.close()


def test_slow_catalog_keeps_gui_heartbeat_running(context, monkeypatch):
    app, config, layout = context
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    original = RunCatalog._read_all_runs
    def slow(catalog):
        entered.set()
        release.wait(2)
        result = original(catalog)
        finished.set()
        return result
    monkeypatch.setattr(RunCatalog, '_read_all_runs', slow)
    page = ApprovedMeterPage(config, layout)
    timer = QTimer()
    ticks = []
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(5)
    try:
        assert not finished.is_set(), 'constructor waited for the slow network scan'
        wait_until(lambda: entered.is_set() and len(ticks) >= 3)
        assert not finished.is_set()
        assert not page.query_button.isEnabled()
        release.set()
        wait_until(lambda: page.schema_ready)
        assert page.dataset_combo.currentData() == 'approved_meter_normalized'
    finally:
        release.set()
        timer.stop()
        dispose(page)


def test_period_switch_and_run_selection_do_no_catalog_io_on_gui(context, monkeypatch):
    app, config, layout = context
    page = ApprovedMeterPage(config, layout)
    try:
        wait_until(lambda: page.schema_ready)
        gui_thread = threading.get_ident()
        for name in ('list_runs', 'get', '_epoch', '_tombstone_ids'):
            original = getattr(RunCatalog, name)
            def guarded(self, *args, _original=original, **kwargs):
                assert threading.get_ident() != gui_thread, 'catalog I/O on GUI thread'
                return _original(self, *args, **kwargs)
            monkeypatch.setattr(RunCatalog, name, guarded)
        page.period_combo.setCurrentIndex(page.period_combo.findData('2026-09'))
        assert page.source_run_ids() == ('r-20261117T120000-bbbbbbbb',)
        wait_until(lambda: page.schema_ready)
        assert '2026-09' in page.active_source_sql
    finally:
        dispose(page)


def test_new_reload_discards_old_result_and_recovers_after_error(context, monkeypatch):
    app, config, layout = context
    entered, release = threading.Event(), threading.Event()
    original = RunCatalog._read_all_runs
    calls = []
    def delayed(catalog):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            release.wait(2)
            raise OSError('old request failed')
        return original(catalog)
    monkeypatch.setattr(RunCatalog, '_read_all_runs', delayed)
    page = ApprovedMeterPage(config, layout)
    try:
        wait_until(entered.is_set)
        add_run(layout, '2026-11', 'cccccccc')
        page.reload()
        release.set()
        wait_until(lambda: page.schema_ready)
        assert page.period_combo.currentData() == '2026-11'
        assert page.snapshot_combo.currentData() == 'r-20261117T120000-cccccccc'
        assert 'old request failed' not in page.page_label.text()
    finally:
        release.set()
        dispose(page)


def test_source_factory_pins_selection_and_rechecks_deleted_manifest(context):
    app, config, layout = context
    page = ApprovedMeterPage(config, layout)
    try:
        wait_until(lambda: page.schema_ready)
        factory = page.source_sql_factory()
        page.period_combo.setCurrentIndex(page.period_combo.findData('2026-09'))
        with ThreadPoolExecutor(1) as executor:
            sql = executor.submit(factory).result()
        assert '2026-10' in sql and '2026-09' not in sql
        layout.run_manifest_path('r-20261117T120000-aaaaaaaa').unlink()
        with ThreadPoolExecutor(1) as executor:
            with pytest.raises(Exception, match='bulunamadı'):
                executor.submit(factory).result()
    finally:
        dispose(page)


def test_current_catalog_error_is_visible_and_refresh_recovers(context, monkeypatch):
    app, config, layout = context
    original = RunCatalog._read_all_runs
    def unavailable(catalog):
        raise OSError('network unavailable')
    monkeypatch.setattr(RunCatalog, '_read_all_runs', unavailable)
    page = ApprovedMeterPage(config, layout)
    try:
        wait_until(lambda: not page._catalog_loading)
        assert not page.query_button.isEnabled()
        assert page.period_combo.count() == 0
        assert 'yüklenemedi' in page.page_label.text()
        assert 'network unavailable' in page.catalog_status.toolTip()
        monkeypatch.setattr(RunCatalog, '_read_all_runs', original)
        page.refresh_button.click()
        wait_until(lambda: page.schema_ready)
        assert page.query_button.isEnabled()
    finally:
        dispose(page)


def test_reload_preserves_selected_run_and_explicit_raw_view(context):
    app, config, layout = context
    add_run(layout, '2026-10', 'dddddddd')
    page = ApprovedMeterPage(config, layout)
    try:
        wait_until(lambda: page.schema_ready)
        page.snapshot_combo.setCurrentIndex(page.snapshot_combo.findData('r-20261117T120000-aaaaaaaa'))
        index = page.dataset_combo.findData('approved_meter')
        page._remember_user_view(index)
        page.dataset_combo.setCurrentIndex(index)
        page.reload()
        wait_until(lambda: page.schema_ready)
        assert page.snapshot_combo.currentData() == 'r-20261117T120000-aaaaaaaa'
        assert page.dataset_combo.currentData() == 'approved_meter'
        page.snapshot_combo.setCurrentIndex(page.snapshot_combo.findData('__all__'))
        assert set(page.source_run_ids()) == {
            'r-20261117T120000-aaaaaaaa', 'r-20261117T120000-dddddddd'}
        wait_until(lambda: page.schema_ready)
        assert '2026-09' not in page.active_source_sql
    finally:
        dispose(page)


def test_empty_catalog_disables_query_without_loading_forever(context):
    app, config, layout = context
    for path in layout.run_manifests.glob('*.json'):
        path.unlink()
    page = ApprovedMeterPage(config, layout)
    try:
        wait_until(lambda: not page._catalog_loading)
        assert page.period_combo.count() == 0
        assert not page.query_button.isEnabled()
        assert not page.catalog_timer.isActive()
    finally:
        dispose(page)


def test_revisiting_meter_page_does_not_check_smb_epoch_on_gui(context, monkeypatch):
    from lum_app.desktop.main_window import MainWindow
    app, config, layout = context
    window = MainWindow(config, layout)
    index = window._page_names.index('meter_page')
    window.navigation.setCurrentRow(index)
    page = window.meter_page
    try:
        wait_until(lambda: page.schema_ready)
        def forbidden():
            raise AssertionError('SMB cache check on GUI activation')
        monkeypatch.setattr(page.catalog, 'cache_is_stale', forbidden)
        window.navigation.setCurrentRow(0)
        window.navigation.setCurrentRow(index)
        assert page._catalog_loading
        wait_until(lambda: page.schema_ready)
        assert window.stack.currentWidget() is page
    finally:
        dispose(page)
        window.close()
