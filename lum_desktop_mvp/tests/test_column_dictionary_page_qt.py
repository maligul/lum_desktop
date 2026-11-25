"""Windows Qt acceptance tests for editable shared column terminology."""
import json
import time

import pytest
pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.main_window import MainWindow
from lum_app.desktop.screens.column_dictionary import ColumnDictionaryPage
from lum_app.paths import RootLayout


def _wait(app, condition, seconds=4):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError('Timed out waiting for dictionary worker')


def _page(tmp_path):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    page = ColumnDictionaryPage(config, RootLayout(tmp_path))
    _wait(app, lambda: not page.busy)
    return app, page


def test_dictionary_page_can_save_and_undo_entry(tmp_path, monkeypatch):
    app, page = _page(tmp_path)
    page.group_combo.setCurrentIndex(page.group_combo.findData('monthly_summary'))
    page.dataset_combo.setCurrentIndex(page.dataset_combo.findData('production'))
    page.column_combo.setEditText('meterId')
    page.display_edit.setText('Sayac Kimligi')
    page.canonical_edit.setText('meter_id')
    page.save_button.click()
    _wait(app, lambda: page._snapshot['revision'] == 1 and not page.busy)
    result = page.store.read()
    assert result['entries']['monthly_summary']['production']['meterId']['display_name'] == 'Sayac Kimligi'
    assert page.history_table.rowCount() >= 1
    page.history_table.selectRow(0)
    # Avoid blocking the UI with confirmation; test the worker entry point.
    page._run_change('undo', 1)
    _wait(app, lambda: page._snapshot['revision'] == 2 and not page.busy)
    assert page.store.read()['entries'] == {}
    page.close()


def test_main_window_has_lazy_dictionary_page(tmp_path):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    window = MainWindow(config, RootLayout(tmp_path))
    assert 'column_dictionary_page' not in window._page_instances
    index = window._page_names.index('column_dictionary_page')
    window.navigation.setCurrentRow(index)
    _wait(app, lambda: 'column_dictionary_page' in window._page_instances)
    assert window.stack.currentWidget() is window.column_dictionary_page
    window.close()


def test_catalog_metadata_discovery_has_no_parquet_dependency(tmp_path):
    app, page = _page(tmp_path)
    layout = RootLayout(tmp_path)
    manifest = layout.run_manifest_path('r-dictionary-example')
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'run_id': 'r-dictionary-example', 'group': 'monthly_summary',
        'period': '2026-09', 'status': 'success', 'extracted_at': '2026-09-01T00:00:00+03:00',
        'datasets': {'production': {'files': ['fake.parquet'], 'schema_complete': True,
                                    'columns': [{'name': 'meterId', 'data_type': 'VARCHAR'}]}}
    }), encoding='utf-8')
    page.group_combo.setCurrentIndex(page.group_combo.findData('monthly_summary'))
    page.dataset_combo.setCurrentIndex(page.dataset_combo.findData('production'))
    page.discover_button.click()
    _wait(app, lambda: not page.busy)
    assert page.column_combo.findData('meterId') >= 0
    page.close()


def test_busy_save_prevents_changing_field_identity(tmp_path):
    _, page = _page(tmp_path)
    page._set_busy(True, 'testing')
    assert not page.group_combo.isEnabled()
    assert not page.dataset_combo.isEnabled()
    assert not page.column_combo.isEnabled()
    assert not page.display_edit.isEnabled()
    page._set_busy(False)
    assert page.group_combo.isEnabled()
    page.close()
