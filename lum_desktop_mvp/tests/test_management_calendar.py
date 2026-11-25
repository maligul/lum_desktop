"""The date picked in the Turkish calendar must never leak into EPYS period payloads."""
from __future__ import annotations


import pytest

pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.screens import data_management as module
from lum_app.paths import RootLayout


def _make_page(tmp_path, monkeypatch, job):
    app = QApplication.instance() or QApplication([])
    page = module.DataManagementPage(AppConfig(), RootLayout(tmp_path))
    page.username_edit.setText('test')
    page.password_edit.setText('test')
    page.job_combo.setCurrentIndex(page.job_combo.findData(job))
    page.refresh_combo.setCurrentIndex(page.refresh_combo.findData('full'))
    monkeypatch.setattr(page.catalog, 'list_runs', lambda **kwargs: [])
    queue = []
    monkeypatch.setattr(page, '_start_worker', queue.append)
    periods = []

    class Pipeline:
        def __init__(self, *args):
            pass

        def run(self, period, **kwargs):
            periods.append(period)
            return {'status': 'success'}

    monkeypatch.setattr(module, 'MonthlySummaryPipeline', Pipeline)
    monkeypatch.setattr(module, 'ApprovedMeterPipeline', Pipeline)
    monkeypatch.setattr(module, 'TgtProvider', lambda *args: None)
    monkeypatch.setattr(module, 'ApiClient', lambda *args: None)
    return app, page, periods, queue


def test_calendar_has_turkish_date_and_popup(tmp_path, monkeypatch):
    app, page, _, _ = _make_page(tmp_path, monkeypatch, 'monthly')
    try:
        assert page.period_edit.calendarPopup()
        assert page.period_edit.displayFormat() == 'dd.MM.yyyy'
        assert page.period_edit.locale().name() == 'tr_TR'
        assert page.period_edit.calendarWidget().locale().name() == 'tr_TR'
    finally:
        page.close()
        app.processEvents()


@pytest.mark.parametrize(('day', 'expected'), [
    (QDate(2026, 9, 1), '2026-09'),
    (QDate(2026, 9, 28), '2026-09'),
    (QDate(2026, 8, 31), '2026-08'),
])
@pytest.mark.parametrize('job', ['monthly', 'approved_meter'])
def test_pipeline_receives_only_original_period_string(tmp_path, monkeypatch, day, expected, job):
    app, page, periods, queue = _make_page(tmp_path, monkeypatch, job)
    try:
        page.period_edit.setDate(day)
        page.start()
        assert len(queue) == 1
        queue[0].function(lambda *args: None)
        assert periods == [expected]
        assert page.log.toPlainText().startswith(expected + ' dönemi')
    finally:
        page.close()
        app.processEvents()
