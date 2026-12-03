"""v0.1.38: stuck 'running' runs are closed from one checkbox dialog (no typed Run ID)."""
from __future__ import annotations

import threading

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from lum_app.config import AppConfig  # noqa: E402
from lum_app.desktop.screens import trash as module  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage.run_maintenance import AbandonedRun, RunMaintenanceError  # noqa: E402

RUNS = [AbandonedRun('r-zombie-1', 'hourly_detail', '2026-08', 1697.8, 195, 10_000_000),
        AbandonedRun('r-zombie-2', 'hourly_detail', '2026-08', 1682.6, 8, 4_000),
        AbandonedRun('r-zombie-3', 'approved_meter', '2026-07', 936.1, 1, 500)]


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


def _patch(monkeypatch, *, accept, selected, fail=()):
    calls = {'find_main': [], 'marked': []}

    def find(layout):
        calls['find_main'].append(threading.current_thread() is threading.main_thread())
        return list(RUNS)

    def mark(layout, run_id):
        calls['marked'].append((run_id, threading.current_thread() is threading.main_thread()))
        if run_id in fail:
            raise RunMaintenanceError('kilit alinamadi')
        return {'run_id': run_id}

    class FakeDialog:
        def __init__(self, candidates, parent=None):
            calls['shown'] = [item.run_id for item in candidates]

        def exec(self):
            return QDialog.Accepted if accept else QDialog.Rejected

        def selected_run_ids(self):
            return list(selected)
    monkeypatch.setattr(module, 'find_abandoned_runs', find)
    monkeypatch.setattr(module, 'mark_abandoned', mark)
    monkeypatch.setattr(module, 'AbandonedRunsDialog', FakeDialog)
    return calls


def test_one_click_closes_all_selected_off_thread(page, monkeypatch, wait_for_qt):
    calls = _patch(monkeypatch, accept=True, selected=[r.run_id for r in RUNS])
    changed = []
    page.data_changed.connect(lambda: changed.append(1))
    page.find_abandoned()
    wait_for_qt(lambda: len(calls['marked']) == 3 and not page._busy)
    assert calls['find_main'] == [False]
    assert calls['shown'] == [r.run_id for r in RUNS]
    assert all(main is False for _, main in calls['marked'])
    wait_for_qt(lambda: changed)
    assert '3 çekim kapatıldı' in page.status_label.text()


def test_cancel_or_empty_selection_changes_nothing(page, monkeypatch, wait_for_qt):
    for accept, selected in ((False, ['r-zombie-1']), (True, [])):
        calls = _patch(monkeypatch, accept=accept, selected=selected)
        page.find_abandoned()
        wait_for_qt(lambda: calls['find_main'] and not page._busy)
        page.pool.waitForDone(3000)
        QApplication.instance().processEvents()
        assert calls['marked'] == []


def test_partial_failure_is_reported_per_run(page, monkeypatch, wait_for_qt):
    calls = _patch(monkeypatch, accept=True, selected=['r-zombie-1', 'r-zombie-3'],
                   fail=('r-zombie-3',))
    page.find_abandoned()
    wait_for_qt(lambda: len(calls['marked']) == 2 and not page._busy)
    text = page.status_label.text()
    assert '1 çekim kapatıldı' in text and 'r-zombie-3' in text


def test_dialog_lists_all_checked_by_default():
    app = QApplication.instance() or QApplication([])
    dialog = module.AbandonedRunsDialog(RUNS)
    assert dialog.selected_run_ids() == [r.run_id for r in RUNS]
    dialog.list.item(1).setCheckState(module.Qt.Unchecked)
    assert dialog.selected_run_ids() == ['r-zombie-1', 'r-zombie-3']
    dialog.list.item(0).setCheckState(module.Qt.Unchecked)
    dialog.list.item(2).setCheckState(module.Qt.Unchecked)
    assert not dialog.close_button.isEnabled()
    dialog.deleteLater()
    app.processEvents()


def test_no_candidates_reports_plainly(page, monkeypatch, wait_for_qt):
    monkeypatch.setattr(module, 'find_abandoned_runs', lambda layout: [])
    page.find_abandoned()
    wait_for_qt(lambda: 'takılı' in page.status_label.text().lower() and not page._busy)
