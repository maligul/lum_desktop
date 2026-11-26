import pytest
pytest.importorskip('PySide6')
pytest.importorskip('pyarrow')
from PySide6.QtWidgets import QApplication
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.desktop.screens.data_management import DataManagementPage
from lum_app.etl.cancellation import CancellationToken


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    widget=DataManagementPage(AppConfig(), RootLayout(tmp_path))
    yield widget
    widget.close()


def test_stop_button_enabled_only_while_running(page):
    assert not page.stop_button.isEnabled()
    page.running=True
    page._current_token=CancellationToken()
    page.stop_button.setEnabled(True)
    page.stop()
    assert not page.stop_button.isEnabled()
    assert 'Durdurma' in page.status_label.text()


def test_stop_clicked_twice_requests_once_without_killing_worker(page):
    page.running=True
    token=CancellationToken()
    page._current_token=token
    page.stop_button.setEnabled(True)
    page.stop();first=token.requested_at
    page.stop()
    assert token.requested and token.requested_at==first
    assert page.running


def test_gui_releases_busy_state_after_stopped_result_and_error(page):
    page.running=True
    page._current_token=CancellationToken()
    page._on_success({'status':'stopped_partial','run_id':'r-1','error_count':0})
    assert not page.running and page.start_button.isEnabled()
    assert not page.stop_button.isEnabled()
    assert 'Durduruldu' in page.status_label.text()


def test_resume_list_is_explicit_and_not_loaded_at_startup(tmp_path, monkeypatch):
    from lum_app.desktop.screens import data_management as module
    from lum_app.storage.catalog import RunInfo
    from datetime import datetime, UTC
    from lum_app.atomic import atomic_write_json
    app = QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path)
    page = module.DataManagementPage(AppConfig(), layout)
    assert page.resume_combo.count() == 1
    assert page.resume_combo.currentData() is None
    runs_dir = layout.run_manifests
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = layout.run_manifest_path('r-test')
    now = datetime.now(UTC).isoformat()
    atomic_write_json(path, {'run_id':'r-test', 'group':'monthly_summary',
        'period':'2026-09', 'status':'stopped_partial', 'started_at':now,
        'extracted_at':now, 'datasets':{}, 'parameters':{'pipeline':'monthly_summary'}})
    page.period_edit.setDate(__import__('PySide6.QtCore', fromlist=['QDate']).QDate(2026,9,1))
    page.reload_resume_candidates()
    assert page.resume_combo.count() == 2
    assert page.resume_combo.itemData(1) == 'r-test'
    page.close()


def test_invalid_resume_rejected_before_worker_starts(page, monkeypatch):
    from lum_app.desktop.screens import data_management as module
    from lum_app.storage.catalog import RunInfo
    from datetime import datetime, UTC
    from lum_app.atomic import atomic_write_json
    from PySide6.QtCore import QDate
    now = datetime.now(UTC).isoformat()
    period='2026-09'
    page.period_edit.setDate(QDate(2026,9,1))
    page.job_combo.setCurrentIndex(page.job_combo.findData('hourly_production'))
    page.refresh_combo.setCurrentIndex(page.refresh_combo.findData('full'))
    page.username_edit.setText('fake'); page.password_edit.setText('fake')
    path=page.layout.run_manifest_path('r-testbad')
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, {'run_id':'r-testbad','group':'hourly_detail','period':period,
        'status':'stopped_partial','started_at':now,'extracted_at':now,'datasets':{},
        'parameters':{'pipeline':'hourly_detail','refresh_mode':'missing',
                      'datasets':['production'],'source_run_ids':{'production':'r-source'}}})
    page.resume_combo.addItem('test', 'r-testbad')
    page.resume_combo.setCurrentIndex(page.resume_combo.count()-1)
    queued=[]
    monkeypatch.setattr(page, '_start_worker', queued.append)
    monkeypatch.setattr(module.QMessageBox, 'warning', lambda *a: None)
    tgt_calls = []
    monkeypatch.setattr(module, 'TgtProvider', lambda *a: tgt_calls.append(a))
    page.start()
    # B1 (v0.1.29): manifest validation touches SMB, so it runs in the worker,
    # never on the Qt thread. It must still reject before any CAS/EPYS/ETL work.
    assert len(queued) == 1
    with pytest.raises(ValueError):
        queued[0].function(lambda *args: None)
    assert tgt_calls == []
    page.running = False
