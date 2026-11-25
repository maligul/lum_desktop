"""Windows/Qt acceptance for responsive Trash preview and separated panels."""
import time

import pytest
pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication, QMessageBox

from lum_app.config import AppConfig
from lum_app.desktop.screens.data_management import DataManagementPage
from lum_app.paths import RootLayout


def _until(predicate, seconds=4.0):
    app = QApplication.instance() or QApplication([])
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    assert predicate(), 'Qt worker did not finish'


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    layout = RootLayout(tmp_path)
    folder = layout.run_data_dir('monthly_summary', '2026-09', 'r-preview')
    folder.mkdir(parents=True)
    part = folder/'part.parquet'
    part.write_bytes(b'PAR1')
    manifest = layout.run_manifest_path('r-preview')
    manifest.parent.mkdir(parents=True)
    import json
    manifest.write_text(json.dumps({
        'run_id': 'r-preview', 'group': 'monthly_summary', 'period': '2026-09',
        'status': 'success', 'started_at': '2026-09-01T00:00:00+03:00',
        'datasets': {'production': {'files': [part.relative_to(layout.root).as_posix()]}},
    }))
    widget = DataManagementPage(config, layout)
    widget.period_edit.setDate(QDate(2026, 9, 1))
    widget.delete_period_edit.setDate(QDate(2026, 9, 1))
    widget.list_delete_candidates()
    _until(lambda: not widget._trash_busy)
    widget.delete_run_combo.setCurrentIndex(widget.delete_run_combo.findData('r-preview'))
    yield widget
    _until(lambda: not widget._trash_busy)
    widget.close()


def test_management_uses_independent_collapsible_sections(page):
    assert page.fetch_section.is_expanded()
    assert not page.trash_section.is_expanded()
    page.trash_section.toggle_button.click()
    assert page.trash_section.is_expanded()
    page.fetch_section.toggle_button.click()
    assert not page.fetch_section.is_expanded()
    page.delete_period_edit.setDate(QDate(2026, 8, 1))
    assert page.period_edit.date().month() == 9  # delete period is independently selectable


def test_preview_is_scheduled_without_scanning_gui_thread(page, monkeypatch):
    queued = []
    monkeypatch.setattr(page, '_start_worker', queued.append)
    page.preview_selected_trash()
    assert len(queued) == 1  # scans only when worker actually runs
    assert page._trash_busy
    assert page.trash_activity_bar.isVisible() or page.trash_activity_bar.maximum() == 0
    assert 'haz' in page.trash_preview_label.text().lower()
    queued[0].run()  # complete the otherwise deferred task on test thread
    _until(lambda: not page._trash_busy)
    assert page._trash_preview.run_id == 'r-preview'
    assert '4 bayt' in page.trash_preview_label.text()


def test_move_reuses_preview_without_main_thread_rescan(page, monkeypatch):
    page.preview_selected_trash()
    _until(lambda: not page._trash_busy)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args, **kwargs: QMessageBox.Yes)
    queued = []
    monkeypatch.setattr(page, '_start_worker', queued.append)
    page.move_selected_to_trash()
    assert len(queued) == 1
    assert page._trash_busy
    assert page.layout.run_manifest_path('r-preview').exists()
    queued[0].run()
    _until(lambda: not page._trash_busy)
    assert not page.layout.run_manifest_path('r-preview').exists()


def test_first_move_click_previews_in_background_before_confirmation(page, monkeypatch):
    queued = []
    monkeypatch.setattr(page, '_start_worker', queued.append)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args, **kwargs: QMessageBox.Yes)
    page.show()
    page.trash_section.set_expanded(True)
    page.move_selected_to_trash()
    assert len(queued) == 1
    assert page.layout.run_manifest_path('r-preview').exists()
    preview_worker = queued.pop(0)
    preview_worker.run()
    _until(lambda: len(queued) == 1)
    move_worker = queued.pop(0)
    move_worker.run()
    _until(lambda: not page._trash_busy)
    assert not page.layout.run_manifest_path('r-preview').exists()
