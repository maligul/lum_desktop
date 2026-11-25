"""Do not block a completed Trash operation reloading every visited data page."""
import time

import pytest
pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.main_window import MainWindow
from lum_app.paths import RootLayout


def _row(window, name):
    return window._page_names.index(name)


def _wait_for_trash(window):
    end = time.monotonic() + 3.0
    app = QApplication.instance()
    while time.monotonic() < end:
        app.processEvents()
        if not window._page_instances['trash_page']._busy:
            return
        time.sleep(0.01)
    assert not window._page_instances['trash_page']._busy


def test_change_marks_inactive_pages_dirty_until_revisited(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = MainWindow(AppConfig(), RootLayout(tmp_path))
    monthly = window._ensure_page('monthly_page')
    calls = []
    monkeypatch.setattr(monthly, 'reload', lambda: calls.append('monthly'))
    window.navigation.setCurrentRow(_row(window, 'trash_page'))
    _wait_for_trash(window)
    window._reload_data_pages()
    assert calls == []  # no expensive synchronous I/O while moving a run
    window.navigation.setCurrentRow(_row(window, 'monthly_page'))
    assert calls == ['monthly']
    window.navigation.setCurrentRow(_row(window, 'trash_page'))
    _wait_for_trash(window)  # TrashPage has no `catalog` property
    window.close()
