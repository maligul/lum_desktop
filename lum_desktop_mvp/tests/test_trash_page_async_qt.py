"""Trash page must stay interactive while a remote journal list is loaded."""
import threading
import time
import pytest
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.desktop.screens.trash import TrashPage
from lum_app.storage.trash import TrashService


def _wait(predicate):
    app = QApplication.instance() or QApplication([])
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    assert predicate()


def test_trash_page_does_not_read_journals_on_main_thread(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    seen = []
    def list_items(self):
        seen.append(threading.current_thread())
        if threading.current_thread() == threading.main_thread():
            raise AssertionError('Trash journal IO on Qt main thread')
        return []
    monkeypatch.setattr(TrashService, 'list_items', list_items)
    page = TrashPage(AppConfig(), RootLayout(tmp_path))
    _wait(lambda: bool(seen) and not page._busy)
    assert all(item != threading.main_thread() for item in seen)
    assert page.table.rowCount() == 0
    page.close()
