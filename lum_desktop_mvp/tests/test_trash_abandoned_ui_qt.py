"""v0.1.37: Trash screen finds and closes stuck 'running' runs, with exact-ID confirmation."""
from __future__ import annotations

import threading

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from lum_app.config import AppConfig  # noqa: E402
from lum_app.desktop.screens import trash as module  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage.run_maintenance import AbandonedRun  # noqa: E402

CANDIDATE = AbandonedRun('r-zombie', 'hourly_detail', '2026-08', 1581.9, 195, 10_000_000)


@pytest.fixture
def page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    monkeypatch.setattr(module.TrashService, 'list_items', lambda self: [])
    widget = module.TrashPage(AppConfig(), layout)
    widget.pool.waitForDone(3000)
    app.processEvents()
    yield widget
    widget.pool.waitForDone(3000)
    widget.close()


def _setup(monkeypatch, *, choice, typed, confirm=QMessageBox.Yes):
    calls = {'find_threads': [], 'marked': []}

    def find(layout):
        calls['find_threads'].append(threading.current_thread() is threading.main_thread())
        return [CANDIDATE]

    def mark(layout, run_id):
        calls['marked'].append((run_id, threading.current_thread() is threading.main_thread()))
        return {'run_id': run_id}
    monkeypatch.setattr(module, 'find_abandoned_runs', find)
    monkeypatch.setattr(module, 'mark_abandoned', mark)
    monkeypatch.setattr(QInputDialog, 'getItem', lambda *a, **k: (choice, choice is not None))
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **k: (typed, typed is not None))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: confirm)
    monkeypatch.setattr(QMessageBox, 'information', lambda *a, **k: None)
    return calls


def test_find_and_close_requires_exact_run_id(page, monkeypatch, wait_for_qt):
    label = page._abandoned_label(CANDIDATE)
    calls = _setup(monkeypatch, choice=label, typed='r-zombie')
    changed = []
    page.data_changed.connect(lambda: changed.append(1))
    page.find_abandoned()
    wait_for_qt(lambda: calls['marked'])
    assert calls['find_threads'] == [False]                 # scan off the GUI thread
    assert calls['marked'] == [('r-zombie', False)]         # write off the GUI thread
    wait_for_qt(lambda: changed)


def test_wrong_id_or_cancel_changes_nothing(page, monkeypatch, wait_for_qt):
    label = page._abandoned_label(CANDIDATE)
    for choice, typed, confirm in ((label, 'r-zombi', QMessageBox.Yes),
                                   (None, None, QMessageBox.Yes),
                                   (label, 'r-zombie', QMessageBox.No)):
        calls = _setup(monkeypatch, choice=choice, typed=typed, confirm=confirm)
        page.find_abandoned()
        wait_for_qt(lambda: calls['find_threads'] and not page._busy)
        page.pool.waitForDone(3000)
        QApplication.instance().processEvents()
        assert calls['marked'] == []


def test_no_candidates_reports_plainly(page, monkeypatch, wait_for_qt):
    monkeypatch.setattr(module, 'find_abandoned_runs', lambda layout: [])
    page.find_abandoned()
    wait_for_qt(lambda: 'takılı' in page.status_label.text().lower() and not page._busy)
