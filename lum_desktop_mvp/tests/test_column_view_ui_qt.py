"""v0.1.41 D1: "Sütunları Düzenle" dialog and its effect on query/export."""
from __future__ import annotations

import pytest

pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from lum_app.config import AppConfig, PathsConfig  # noqa: E402
from lum_app.desktop.column_view_dialog import ColumnViewDialog  # noqa: E402
from lum_app.desktop.screens.base import ExplorerPage  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage.column_views import ColumnView, ColumnViewStore  # noqa: E402

SOURCE = "SELECT * FROM (VALUES (1, 'x', 10.5), (2, 'y', 20.0)) t(id, name, mwh)"
COLUMNS = ('id', 'name', 'mwh')
LABELS = {'mwh': 'Üretim (MWh)'}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_dialog_reorders_hides_and_returns_view(app):
    dialog = ColumnViewDialog(COLUMNS, ColumnView(), LABELS, {})
    assert dialog.list.item(2).text() == 'Üretim (MWh)'
    assert dialog.list.item(2).toolTip() == 'mwh'
    dialog.list.setCurrentRow(2)
    dialog.move_top()
    dialog.list.item(2).setCheckState(Qt.Unchecked)         # 'name' is now third
    view = dialog.current_view()
    assert view.order == ('mwh', 'id', 'name') and view.hidden == frozenset({'name'})
    dialog.show_all()
    assert dialog.current_view().hidden == frozenset()
    dialog.reset()
    assert dialog.current_view().is_default()          # stored as "no customisation"
    assert [dialog.list.item(r).toolTip() for r in range(3)] == list(COLUMNS)
    dialog.deleteLater()


def test_dialog_cannot_hide_every_column(app):
    dialog = ColumnViewDialog(COLUMNS, ColumnView(), {}, {})
    for row in range(dialog.list.count()):
        dialog.list.item(row).setCheckState(Qt.Unchecked)
    assert not dialog.ok_button.isEnabled()
    dialog.list.item(0).setCheckState(Qt.Checked)
    assert dialog.ok_button.isEnabled()
    dialog.deleteLater()


def test_dialog_search_filters_rows_without_changing_view(app):
    dialog = ColumnViewDialog(COLUMNS, ColumnView(), LABELS, {})
    dialog.search.setText('üret')
    hidden_rows = [dialog.list.item(r).isHidden() for r in range(3)]
    assert hidden_rows == [True, True, False]
    assert dialog.current_view().is_default()
    dialog.deleteLater()


def test_dialog_applies_named_view(app):
    named = {'Kısa': ColumnView(order=('mwh', 'id', 'name'), hidden=frozenset({'name'}))}
    dialog = ColumnViewDialog(COLUMNS, ColumnView(), {}, named)
    dialog.saved_combo.setCurrentIndex(dialog.saved_combo.findText('Kısa'))
    dialog.load_saved()
    assert dialog.current_view() == named['Kısa']
    dialog.deleteLater()


class _Page(ExplorerPage):
    def build_source_sql(self) -> str:
        return SOURCE


@pytest.fixture
def page(app, tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    config = AppConfig(paths=PathsConfig(common_root_dir=str(layout.root),
                                         local_cache_dir=str(tmp_path / 'cache')))
    widget = _Page(config, layout, 'T', 'D')
    widget.schema_timer.stop()
    widget.active_source_sql = SOURCE
    yield widget
    widget.thread_pool.waitForDone(5000)
    widget.close()


def _query(page, wait_for_qt):
    page.query(reset_offset=True)
    wait_for_qt(lambda: not page.busy and page.model.result is not None)
    page.thread_pool.waitForDone(5000)
    QApplication.instance().processEvents()
    return page.model.result


def test_page_query_follows_saved_view_and_remembers_it(page, monkeypatch, wait_for_qt):
    result = _query(page, wait_for_qt)
    assert [c.name for c in result.columns] == list(COLUMNS)
    view = ColumnView(order=('mwh', 'id', 'name'), hidden=frozenset({'name'}))

    class Accepting:
        def __init__(self, *a, **k):
            pass

        def exec(self):
            return QDialog.Accepted

        def current_view(self):
            return view

        def named_changes(self):
            return {}
    monkeypatch.setattr('lum_app.desktop.screens.base.ColumnViewDialog', Accepting)
    page.edit_columns()
    wait_for_qt(lambda: not page.busy and page.model.result is not None
                and [c.name for c in page.model.result.columns] == ['mwh', 'id'])
    assert page.model.result.rows[0] == (10.5, 1)
    assert '2/3 sütun' in page.columns_button.text()
    # Remembered per screen scope (local store), so a new page instance uses it.
    store = ColumnViewStore(page.config.local_cache)
    assert store.last(page.view_scope()) == view


def test_export_passes_visible_columns(page, monkeypatch, wait_for_qt, tmp_path):
    ColumnViewStore(page.config.local_cache).save_last(
        page.view_scope(), ColumnView(order=('mwh', 'id', 'name'), hidden=frozenset({'name'})))
    _query(page, wait_for_qt)
    assert [c.name for c in page.model.result.columns] == ['mwh', 'id']   # loaded from store
    captured = {}

    def fake_export(source, filters, output, **kwargs):
        captured.update(kwargs)
        return 2
    monkeypatch.setattr(page.exporter, 'export', fake_export)
    monkeypatch.setattr('lum_app.desktop.screens.base.QFileDialog.getSaveFileName',
                        lambda *a, **k: (str(tmp_path / 'x.xlsx'), ''))
    monkeypatch.setattr('lum_app.desktop.screens.base.QMessageBox.information', lambda *a, **k: None)
    page.raw_headers_check.setChecked(True)
    page.export_excel()
    wait_for_qt(lambda: 'selected_columns' in captured)
    assert captured['selected_columns'] == ('mwh', 'id')
    assert captured['raw_headers'] is True


def test_view_scope_includes_dataset_when_page_has_one(page):
    from PySide6.QtWidgets import QComboBox
    assert page.view_scope() == '_Page'
    page.dataset_combo = QComboBox()
    page.dataset_combo.addItem('Üretim', 'production')
    assert page.view_scope() == '_Page:production'
