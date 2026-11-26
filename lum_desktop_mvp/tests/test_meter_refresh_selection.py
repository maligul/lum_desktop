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


@pytest.mark.parametrize('mode,manual,expected', [
    ('full', None, None),
    # B1 (v0.1.29): "missing" never auto-picks an old run any more ...
    ('missing', None, None),
    # ... resuming happens only from the explicit "Devam edilebilir" list.
    ('missing', 'old-run', 'old-run'),
])
def test_meter_refresh_selection_controls_resume(tmp_path, monkeypatch, mode, manual, expected):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    page = module.DataManagementPage(config, RootLayout(tmp_path))
    page.period_edit.setDate(QDate(2026, 8, 1))
    page.username_edit.setText('test')
    page.password_edit.setText('test')
    page.job_combo.setCurrentIndex(page.job_combo.findData('approved_meter'))
    page.refresh_combo.setCurrentIndex(page.refresh_combo.findData(mode))
    if manual:
        page.resume_combo.addItem('manual', manual)
        page.resume_combo.setCurrentIndex(page.resume_combo.count() - 1)
    searches = []
    def list_runs(**kwargs):
        searches.append(kwargs)
        return [SimpleNamespace(run_id='old-run')]
    monkeypatch.setattr(page.catalog, 'list_runs', list_runs)
    monkeypatch.setattr(page.catalog, 'get', lambda run_id: SimpleNamespace(
        run_id=run_id, manifest_path=tmp_path / 'm.json'))
    monkeypatch.setattr(module, 'read_json', lambda path: {'parameters': {}})
    monkeypatch.setattr(module, 'validate_resume_selection', lambda *a: None)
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
    assert searches == []          # start() never scans the shared folder
    log = page.log.toPlainText()
    assert ('Yarım kalan çekime devam' in log) == bool(expected)
    assert ('Tam yenileme' in log) == (mode == 'full')
    page.running = False
    page.close()
    app.processEvents()
