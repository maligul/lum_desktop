import json
import time
import pytest
pytest.importorskip('PySide6')
pytest.importorskip('pyarrow')
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog

from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.desktop.main_window import MainWindow
from lum_app.desktop.screens.data_management import DataManagementPage
from lum_app.desktop.screens.trash import TrashPage
from lum_app.storage.trash import TrashService


def _until(predicate, seconds=4.0):
    app = QApplication.instance() or QApplication([])
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    assert predicate(), 'Qt background operation did not complete'


def _run(layout):
    folder = layout.run_data_dir('monthly_summary', '2026-09', 'r-test')
    folder.mkdir(parents=True)
    part = folder/'part.parquet'
    part.write_bytes(b'PAR1')
    manifest = layout.run_manifest_path('r-test')
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        'run_id':'r-test','group':'monthly_summary','period':'2026-09',
        'status':'success','started_at':'2026-09-01T00:00:00+03:00',
        'extracted_at':'2026-10-01T09:30:00+03:00',
        'datasets':{'production':{'files':[part.relative_to(layout.root).as_posix()]}},
    }))


@pytest.fixture
def ui(tmp_path):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    layout = RootLayout(tmp_path)
    _run(layout)
    page = DataManagementPage(config, layout)
    page.period_edit.setDate(__import__('PySide6.QtCore', fromlist=['QDate']).QDate(2026,9,1))
    yield page, layout, config
    page.close()


def test_delete_preview_shows_run_and_size(ui):
    page, layout, _ = ui
    page.list_delete_candidates()
    _until(lambda: not page._trash_busy)
    assert page.delete_run_combo.count() >= 2
    page.delete_run_combo.setCurrentIndex(page.delete_run_combo.findData('r-test'))
    page.preview_selected_trash()
    _until(lambda: not page._trash_busy)
    preview = page._trash_preview
    assert preview.run_id == 'r-test'
    assert preview.total_bytes == 4
    assert 'r-test' in page.trash_preview_label.text()


def test_delete_requires_confirmation_and_calls_trash_service_once(ui, monkeypatch):
    page, layout, _ = ui
    page.list_delete_candidates()
    _until(lambda: not page._trash_busy)
    page.delete_run_combo.setCurrentIndex(page.delete_run_combo.findData('r-test'))
    page.preview_selected_trash()
    _until(lambda: not page._trash_busy)
    queued=[]
    monkeypatch.setattr(page, '_start_worker', queued.append)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.No)
    page.move_selected_to_trash()
    assert queued == []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.Yes)
    page.move_selected_to_trash()
    assert len(queued) == 1
    result = queued.pop().function(lambda *args: None)
    assert result['state'] == 'trashed'
    assert not layout.run_manifest_path('r-test').exists()


def test_trash_hidden_from_normal_selectors_and_restore_refreshes(ui):
    page, layout, config = ui
    service=TrashService(layout)
    tid=service.move_to_trash('r-test')['trash_id']
    from lum_app.storage.catalog import RunCatalog
    assert not RunCatalog(layout).list_runs()
    trash = TrashPage(config, layout)
    _until(lambda: not trash._busy)
    assert trash.table.rowCount() == 1
    service.restore(tid)
    trash.reload()
    _until(lambda: not trash._busy)
    assert RunCatalog(layout).list_runs()[0].run_id == 'r-test'
    trash.close()


def test_permanent_delete_separate_id_confirmation(ui, monkeypatch):
    page, layout, config = ui
    tid = TrashService(layout).move_to_trash('r-test')['trash_id']
    trash = TrashPage(config, layout)
    _until(lambda: not trash._busy)
    assert trash.table.rowCount() == 1
    trash.table.selectRow(0)
    queued=[]
    monkeypatch.setattr(trash, '_start_worker', queued.append)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **k: ('wrong', True))
    trash.purge_selected()
    assert queued == []
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **k: ('r-test', True))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.Yes)
    trash.purge_selected()
    assert len(queued) == 1
    queued.pop().function()
    assert not (layout.trash / tid).exists()
    trash.close()


def test_trash_page_constructed_lazily(ui):
    page, layout, config = ui
    window = MainWindow(config, layout)
    assert 'trash_page' not in window._page_instances
    labels = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    index = labels.index('Çöp Kutusu')
    window.navigation.setCurrentRow(index)
    (QApplication.instance() or QApplication([])).processEvents()
    assert 'trash_page' in window._page_instances
    window.close()
