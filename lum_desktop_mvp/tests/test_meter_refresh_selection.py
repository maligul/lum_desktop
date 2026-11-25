from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("duckdb")
pytest.importorskip("pyarrow")
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.screens import data_management as module
from lum_app.paths import RootLayout


@pytest.mark.parametrize('mode,expected', [('full', None), ('missing', 'old-run')])
def test_meter_refresh_selection_controls_resume(tmp_path, monkeypatch, mode, expected):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    page = module.DataManagementPage(config, RootLayout(tmp_path))
    page.period_edit.setDate(QDate(2026, 8, 1))
    page.username_edit.setText('test')
    page.password_edit.setText('test')
    page.job_combo.setCurrentIndex(page.job_combo.findData('approved_meter'))
    page.refresh_combo.setCurrentIndex(page.refresh_combo.findData(mode))
    searches = []
    def list_runs(**kwargs):
        searches.append(kwargs)
        return [SimpleNamespace(run_id='old-run')]
    monkeypatch.setattr(page.catalog, 'list_runs', list_runs)
    workers = []
    monkeypatch.setattr(page, '_start_worker', workers.append)
    captured = {}
    class Pipeline:
        def __init__(self, *args): pass
        def run(self, period, **kwargs):
            captured.update(kwargs)
            return {}
    monkeypatch.setattr(module, 'ApprovedMeterPipeline', Pipeline)
    monkeypatch.setattr(module, 'TgtProvider', lambda *args: None)
    monkeypatch.setattr(module, 'ApiClient', lambda *args: None)
    page.start()
    workers[0].function(lambda *args: None)
    assert captured['resume_run_id'] == expected
    assert bool(searches) == (mode == 'missing')
    log = page.log.toPlainText()
    assert ('Yarım kalan çekime devam' in log) == (mode == 'missing')
    assert ('Tam yenileme' in log) == (mode == 'full')
    page.close()
    app.processEvents()
