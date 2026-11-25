import pytest
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.storage.run_use import has_live_read_leases
from lum_app.storage.query import ColumnInfo, PageResult


class LeasePage(ExplorerPage):
    def build_source_sql(self):
        assert has_live_read_leases(self.layout, self.selected_run_id)
        return 'SELECT 1 AS id'

    def source_run_ids(self):
        return (self.selected_run_id,)


@pytest.fixture
def page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path)
    layout.run_manifests.mkdir(parents=True)
    layout.run_manifest_path('r-one').write_text('{}')
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    widget = LeasePage(config, layout, 'Test', 'Test')
    widget.selected_run_id = 'r-one'
    queued = []
    monkeypatch.setattr(widget, '_start_worker', queued.append)
    yield widget, queued
    widget.close()


def test_query_export_and_suggestions_hold_lease_through_completion(page, monkeypatch, tmp_path):
    widget, queued = page
    widget.schema_ready = True
    widget.active_source_sql = 'SELECT 1 AS id'
    widget.engine.columns = lambda *a: (ColumnInfo('id','INTEGER'),)
    def one_page(*args, **kw):
        assert has_live_read_leases(widget.layout, 'r-one')
        return PageResult((ColumnInfo('id','INTEGER'),), ((1,),), 1, 100, 0, False)
    widget.engine.page = one_page
    widget.query()
    queued.pop().function()
    assert not has_live_read_leases(widget.layout, 'r-one')
    widget._set_busy(False)

    widget.engine.distinct_values = lambda *a, **kw: (
        ('seen',) if has_live_read_leases(widget.layout, 'r-one') else pytest.fail('lease not held'))
    widget._request_suggestions('id', '')
    queued.pop().function()
    assert not has_live_read_leases(widget.layout, 'r-one')

    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(tmp_path/'test.xlsx'),'Excel'))
    widget.exporter.export = lambda *a, **kw: (
        1 if has_live_read_leases(widget.layout, 'r-one') else pytest.fail('export not leased'))
    widget.export_excel()
    queued.pop().function(lambda *a: None)
    assert not has_live_read_leases(widget.layout, 'r-one')


def test_schema_columns_held_under_lease(page):
    widget, queued = page
    widget.engine.columns = lambda *a: (
        (ColumnInfo('id','INTEGER'),) if has_live_read_leases(widget.layout, 'r-one')
        else pytest.fail('schema not leased'))
    widget._load_filter_columns()
    queued.pop().function()
    assert not has_live_read_leases(widget.layout, 'r-one')
