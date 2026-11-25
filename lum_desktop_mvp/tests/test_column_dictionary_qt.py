"""Qt presentation tests: original SQL column identity survives friendly captions."""
import pytest
pytest.importorskip('PySide6')
pytest.importorskip('duckdb')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from lum_app.config import AppConfig
from lum_app.desktop.filter_widget import FilterWidget
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.table_model import PageTableModel
from lum_app.paths import RootLayout
from lum_app.storage.query import ColumnInfo, PageResult


def test_table_and_filter_show_name_but_keep_raw_value_and_filter_key():
    QApplication.instance() or QApplication([])
    info = (ColumnInfo('meterId', 'VARCHAR'),)
    model = PageTableModel()
    model.set_result(PageResult(info, (('000125',),), 1, 100, 0, False))
    model.set_header_labels({'meterId': 'Sayac Kimligi'})
    assert model.headerData(0, Qt.Horizontal, Qt.DisplayRole) == 'Sayac Kimligi'
    assert model.headerData(0, Qt.Horizontal, Qt.ToolTipRole) == 'meterId'
    assert model.data(model.index(0, 0), Qt.UserRole) == '000125'
    fw = FilterWidget()
    fw.set_columns(info, labels={'meterId': 'Sayac Kimligi'})
    assert fw.column_combo.itemText(0).startswith('Sayac Kimligi')
    assert fw.column_combo.currentData() == 'meterId'
    fw.value_edit.setText('000125')
    fw._add_filter()
    assert fw.filters()[0].column == 'meterId'
    assert fw.filters()[0].value == '000125'
    assert fw.table.item(0, 0).text() == 'Sayac Kimligi'
    fw.close()


class DummyPage(ExplorerPage):
    def build_source_sql(self):
        return 'SELECT 1 AS meterId'

    def dictionary_sources(self):
        return (('', 'monthly_summary', 'production'),)


def test_explorer_result_shows_snapshot_header(tmp_path):
    QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    page = DummyPage(config, RootLayout(tmp_path), 'Test', 'Test')
    page.schema_ready = True
    page._dictionary_snapshot = {
        'entries': {'monthly_summary': {'production': {'meterId': {'display_name': 'Sayac Kimligi'}}}}
    }
    result = PageResult((ColumnInfo('meterId', 'VARCHAR'),), (('000125',),), 1, 100, 0, False)
    page._query_succeeded((page.source_generation, 'SELECT 1', result, 0.1))
    assert page.model.headerData(0, Qt.Horizontal, Qt.DisplayRole) == 'Sayac Kimligi'
    assert page.model.data(page.model.index(0, 0), Qt.UserRole) == '000125'
    assert page.filter_widget.column_combo.currentData() == 'meterId'
    page.close()
