"""Windows Qt smoke tests for CAS preflight and visible long-running stage."""
import pytest

pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
pytest.importorskip('pyarrow')

from PySide6.QtWidgets import QApplication
from lum_app.config import AppConfig
from lum_app.desktop.screens import data_management
from lum_app.paths import RootLayout


def test_tgt_button_prefers_environment_credentials_without_exposing_ticket(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    monkeypatch.setenv(config.auth.username_env, 'env-operator')
    monkeypatch.setenv(config.auth.password_env, 'secret-from-environment')
    captured = []

    class FakeTgtProvider:
        def __init__(self, auth, http, credentials):
            captured.append(credentials)
        def get(self):
            return 'TGT-value-must-not-be-shown'

    monkeypatch.setattr(data_management, 'TgtProvider', FakeTgtProvider)
    page = data_management.DataManagementPage(config, RootLayout(tmp_path))
    queued = []
    monkeypatch.setattr(page, '_start_worker', queued.append)
    page.username_edit.clear()
    page.password_edit.clear()
    try:
        page.test_tgt()
        assert len(queued) == 1
        assert queued[0].function() is True
        assert captured[0].username == 'env-operator'
        assert captured[0].password == 'secret-from-environment'
        queued[0].signals.result.emit(True)
        queued[0].signals.finished.emit()
        app.processEvents()
        assert 'TGT-value-must-not-be-shown' not in page.log.toPlainText()
        assert 'TGT-value-must-not-be-shown' not in page.job_activity_label.text()
        assert 'başarılı' in page.job_activity_label.text().lower()
    finally:
        page.close()
        app.processEvents()


def test_job_stage_label_is_updated_from_progress(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = data_management.DataManagementPage(AppConfig(), RootLayout(tmp_path))
    try:
        from lum_app.desktop.job_activity import JobActivity
        page.running = True
        page._job_activity = JobActivity.started(at=100.0, stage='Başladı')
        page._on_progress(0, 0, 'Özet Parquet taranıyor')
        assert 'Özet Parquet taranıyor' in page.job_activity_label.text()
        page._finish_job()
        assert not page._job_timer.isActive()
    finally:
        page.close()
        app.processEvents()


def test_starting_resumed_run_does_not_read_remote_manifest_on_qt_thread(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    page = data_management.DataManagementPage(AppConfig(), RootLayout(tmp_path))
    queued = []
    reads = []
    monkeypatch.setattr(page, '_start_worker', queued.append)
    monkeypatch.setattr(page.catalog, 'get', lambda run_id: reads.append(run_id))
    monkeypatch.setattr(data_management, 'read_json', lambda *_args: {'parameters': {}})
    monkeypatch.setattr(data_management, 'validate_resume_selection', lambda *args: None)
    page.username_edit.setText('test')
    page.password_edit.setText('test')
    page.resume_combo.addItem('Test resume', 'r-restart')
    page.resume_combo.setCurrentIndex(page.resume_combo.count() - 1)
    try:
        page.start()
        assert reads == [], 'SMB manifest reads must run inside the background worker'
        assert len(queued) == 1
    finally:
        page.close()
        app.processEvents()
