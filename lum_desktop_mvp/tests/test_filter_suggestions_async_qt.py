"""v0.1.36 P2b: suggestions are off-thread, cancellable and never stale."""
from __future__ import annotations

from contextlib import contextmanager
import threading
import time

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication  # noqa: E402

from lum_app.config import AppConfig  # noqa: E402
from lum_app.desktop.filter_widget import FilterSuggestionDialog  # noqa: E402
from lum_app.desktop.screens import base as base_module  # noqa: E402
from lum_app.desktop.screens.monthly_summary import MonthlySummaryPage  # noqa: E402
from lum_app.errors import QueryCancelledError  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage.query import ColumnInfo  # noqa: E402


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    widget = MonthlySummaryPage(AppConfig(), layout)
    widget.schema_timer.stop()
    widget.active_source_sql = 'SELECT 1 AS a'
    widget.schema_ready = True
    widget._known_columns = (ColumnInfo('a', 'INTEGER'),)
    widget.shown, widget.failed = [], []
    widget.filter_widget.set_suggestions = lambda values, column, dtype: widget.shown.append(values)
    widget.filter_widget.suggestions_failed = lambda message: widget.failed.append(message)
    yield widget
    widget.thread_pool.waitForDone(5000)
    widget.close()
    app.processEvents()


def test_no_lease_on_gui_thread_and_request_returns_immediately(page, monkeypatch, wait_for_qt):
    lease_threads = []

    @contextmanager
    def slow_lease(layout, run_ids):
        lease_threads.append(threading.current_thread() is threading.main_thread())
        time.sleep(0.5)                     # SMB guard / Trash contention
        yield
    monkeypatch.setattr(base_module, 'run_read_lease', slow_lease)
    monkeypatch.setattr(page.engine, 'distinct_values', lambda *a, **k: (1,))
    start = time.perf_counter()
    page._request_suggestions('a', '')
    assert time.perf_counter() - start < 0.1
    wait_for_qt(lambda: page.shown == [(1,)])
    assert lease_threads and not any(lease_threads)   # every lease off the GUI thread


def test_older_search_never_overwrites_newer(page, monkeypatch, wait_for_qt):
    # Two workers must run at once even on a 1-CPU test host (pool size = CPUs).
    pool = page.thread_pool
    previous = pool.maxThreadCount()
    pool.setMaxThreadCount(max(4, previous))
    release_old = threading.Event()

    def distinct(source, column, *, search='', limit=100, cancel=None):
        if search == 'old':
            release_old.wait(5)             # ignores cancel on purpose
            return ('OLD',)
        return ('NEW',)
    monkeypatch.setattr(page.engine, 'distinct_values', distinct)
    page._request_suggestions('a', 'old')
    page._request_suggestions('a', 'new')
    wait_for_qt(lambda: page.shown == [('NEW',)])
    release_old.set()
    page.thread_pool.waitForDone(5000)
    QApplication.instance().processEvents()
    assert page.shown == [('NEW',)]
    assert page.failed == []
    pool.setMaxThreadCount(previous)


def test_new_request_source_change_and_dialog_close_cancel(page, monkeypatch, wait_for_qt):
    handles = []

    def distinct(source, column, *, search='', limit=100, cancel=None):
        handles.append(cancel)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if cancel.cancelled:
                raise QueryCancelledError('iptal')
            time.sleep(0.01)
        return ('TIMEOUT',)
    monkeypatch.setattr(page.engine, 'distinct_values', distinct)
    page._request_suggestions('a', 'x')
    wait_for_qt(lambda: len(handles) == 1)
    page._request_suggestions('a', 'y')          # new search cancels the old one
    wait_for_qt(lambda: len(handles) == 2)
    assert handles[0].cancelled and not handles[1].cancelled
    page.filter_widget.suggestions_cancelled.emit()   # dialog closed / İptal
    assert handles[1].cancelled
    page._request_suggestions('a', 'z')
    wait_for_qt(lambda: len(handles) == 3)
    page.source_changed()                         # source switched
    assert handles[2].cancelled
    page.thread_pool.waitForDone(5000)
    QApplication.instance().processEvents()
    assert page.shown == [] and page.failed == []  # cancellation is silent


def test_dialog_offers_cancel_while_busy_and_reports_close():
    app = QApplication.instance() or QApplication([])
    dialog = FilterSuggestionDialog('')
    seen = []
    dialog.cancel_requested.connect(lambda: seen.append('cancel'))
    dialog.set_busy()
    assert dialog.cancel_button.isEnabled() and dialog.elapsed_timer.isActive()
    dialog.cancel_button.click()
    assert seen == ['cancel']
    assert not dialog.cancel_button.isEnabled() and not dialog.elapsed_timer.isActive()
    dialog.set_busy()
    dialog.set_values((1, 2), 'a', 'INTEGER')
    assert not dialog.cancel_button.isEnabled()
    dialog.set_busy()
    dialog.reject()                              # closing while busy cancels too
    assert seen == ['cancel', 'cancel']
    dialog.deleteLater()
    app.processEvents()
