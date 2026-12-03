"""v0.1.35 acceptance (offscreen): page switches never do catalog disk I/O on the GUI thread."""
from __future__ import annotations

import json
import threading
import time

import pytest

pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
from PySide6.QtWidgets import QApplication  # noqa: E402

from lum_app.config import AppConfig, PathsConfig  # noqa: E402
from lum_app.desktop.main_window import MainWindow  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage import catalog as catalog_module  # noqa: E402
from lum_app.storage.catalog import RunCatalog  # noqa: E402

GROUPS = ('monthly_summary', 'approved_meter', 'hourly_detail',
          'approved_meter_hourly_other', 'approved_meter_phase_hourly')


def _write(layout, run_id, group, period='2026-08', status='success', stamp='2026-08-01T10:00:00+03:00'):
    path = layout.run_manifest_path(run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    datasets = {name: {'files': [], 'rows': 0} for name in
                ('production', 'consumption', 'meter_hourly', 'approved_meter', 'errors')}
    path.write_text(json.dumps({'run_id': run_id, 'group': group, 'period': period,
                                'status': status, 'extracted_at': stamp, 'error_count': 1,
                                'datasets': datasets}), encoding='utf-8')


def _pump(app, seconds=0.3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    RunCatalog.reset_background_state()
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    for i, group in enumerate(GROUPS):
        _write(layout, f'r-{group[:6]}-{i}', group)
    app = QApplication.instance() or QApplication([])
    config = AppConfig(paths=PathsConfig(common_root_dir=str(layout.root)))
    windows = []

    def make():
        window = MainWindow(config, layout)
        windows.append(window)
        return window
    yield app, layout, make
    for window in windows:
        window.close()
        window.deleteLater()
    _pump(app, 0.2)
    RunCatalog.reset_background_state()


def _wait_catalog(app, layout):
    assert RunCatalog(layout, background=True).wait_until_idle(5)
    _pump(app, 0.3)


def test_navigation_performs_no_catalog_io_on_gui_thread(env, monkeypatch):
    app, layout, make = env
    window = make()
    _wait_catalog(app, layout)
    main_io = []
    for name in ('_read_all_runs', '_tombstone_ids', '_epoch', 'get'):
        original = getattr(RunCatalog, name)

        def recorder(self, *a, _original=original, _name=name, **k):
            if threading.current_thread() is threading.main_thread():
                main_io.append(_name)
            return _original(self, *a, **k)
        monkeypatch.setattr(RunCatalog, name, recorder)
    rows = window.navigation.count()
    for _ in range(2):
        for row in list(range(rows)) + [2, 4, 1]:
            window.navigation.setCurrentRow(row)
            _pump(app, 0.05)
        RunCatalog(layout).invalidate_cache()   # cache expiry / ETL finished
        _wait_catalog(app, layout)
    # ApprovedMeterPage/Trash/Dictionary already scan in workers; nothing on GUI thread.
    assert main_io == []


def test_visible_page_fills_when_first_snapshot_arrives(env, monkeypatch):
    app, layout, make = env
    gate = threading.Event()
    original = RunCatalog._read_all_runs
    monkeypatch.setattr(RunCatalog, '_read_all_runs',
                        lambda self: (gate.wait(5), original(self))[1])
    window = make()
    window.navigation.setCurrentRow(window._page_names.index('monthly_page'))
    _pump(app, 0.1)
    page = window.monthly_page
    assert page.period_combo.count() == 0          # opened instantly, no data yet
    gate.set()
    _wait_catalog(app, layout)
    assert page.period_combo.count() == 1


def test_selection_is_preserved_when_catalog_changes(env):
    app, layout, make = env
    _write(layout, 'r-ms-old', 'monthly_summary', stamp='2026-08-01T09:00:00+03:00')
    window = make()
    _wait_catalog(app, layout)
    window.navigation.setCurrentRow(window._page_names.index('monthly_page'))
    _pump(app, 0.1)
    page = window.monthly_page
    index = page.snapshot_combo.findData('r-ms-old')
    assert index >= 0
    page.snapshot_combo.setCurrentIndex(index)
    _write(layout, 'r-ms-new', 'monthly_summary', period='2026-09')
    RunCatalog(layout).invalidate_cache()
    _wait_catalog(app, layout)
    other = window._page_names.index('meter_page')
    window.navigation.setCurrentRow(other)
    _pump(app, 0.1)
    window.navigation.setCurrentRow(window._page_names.index('monthly_page'))
    _pump(app, 0.1)
    assert page.period_combo.count() == 2
    assert page.snapshot_combo.currentData() == 'r-ms-old'


def test_catalog_warmup_starts_after_window_is_built(env, monkeypatch):
    app, layout, make = env
    calls = []
    original = RunCatalog.request_refresh
    monkeypatch.setattr(RunCatalog, 'request_refresh',
                        lambda self: (calls.append(1), original(self))[1])
    make()
    assert calls == []        # first screen is built without a competing scan
    _pump(app, 0.2)
    assert calls


def test_window_title_shows_version(env):
    from lum_app import __version__
    app, layout, make = env
    assert make().windowTitle() == f'LÜM Desktop v{__version__}'
