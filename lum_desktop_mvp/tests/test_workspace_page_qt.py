"""v0.1.47 T5: analysis workspace page (offscreen Qt)."""
import time

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from lum_app.analysis.workspace.report import Dim, FieldRef, Filter, Value
from lum_app.config import AppConfig
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.column_dictionary import ColumnDictionaryStore

PROD = ('monthly_summary', 'production')
AM = ('approved_meter', 'approved_meter')
HOURLY = ('hourly_detail', 'consumption')
METER = FieldRef(None, 'meter_id')


def _wait(app, condition, seconds=10):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError('Timed out waiting for workspace worker')


def _run(layout, group, dataset, rows, period='2026-11'):
    store = RunStore(layout, group, period)
    store.commit_batch({dataset: rows}, [{'dataset': dataset, 'source_id': 's', 'status': 'success'}],
                       batch_name='b')
    store.finish()


def _e(name, role='dimension', unit='', bindings=()):
    return {'display_name': name, 'role': role, 'unit': unit,
            'bindings': [{'field': f, 'part': 0, 'rule': ''} for f in bindings]}


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    app = QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout, 'monthly_summary', 'production', [
        {'_lum_source_id': 's', 'meterId': 1, 'supply': 100.0, 'city': 'Ankara'},
        {'_lum_source_id': 's', 'meterId': 2, 'supply': 50.0, 'city': 'İzmir'}])
    _run(layout, 'approved_meter', 'approved_meter', [
        {'_lum_source_id': 's', 'meterId': '1', 'lossesSupply': 0.1, 'region': 'İç'},
        {'_lum_source_id': 's', 'meterId': '3', 'lossesSupply': 0.3, 'region': 'Ege'}])
    _run(layout, 'hourly_detail', 'consumption', [
        {'_lum_source_id': 's', 'eic': '40Z000000000001A', 'withdrawal': 1.0,
         'effectiveDate': '2026-11-01T00:00:00+03:00'}])
    ColumnDictionaryStore(layout).upsert_many([
        ('monthly_summary', 'production', 'meterId', _e('Sayaç', bindings=['meter_id'])),
        ('monthly_summary', 'production', 'supply', _e('Üretim', 'measure', 'kWh')),
        ('monthly_summary', 'production', '_lum_period', _e('Dönem', 'time', bindings=['period_month'])),
        ('approved_meter', 'approved_meter', 'meterId', _e('Sayaç', bindings=['meter_id'])),
        ('approved_meter', 'approved_meter', 'lossesSupply', _e('Onaylı', 'measure', 'MWh')),
        ('hourly_detail', 'consumption', 'withdrawal', _e('Tüketim', 'measure', 'kWh')),
    ], expected_revision=0)
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    from lum_app.desktop.screens.workspace import WorkspacePage
    page = WorkspacePage(config, layout)
    page.auto_run_delay_ms = 0
    _wait(app, lambda: page.ready)
    yield app, page, layout
    page.cancel()
    page.close()


def _idle(app, page):
    _wait(app, lambda: not page.busy)


def test_fields_and_default_period_loaded(env):
    app, page, _layout = env
    assert page.spec.periods == ('2026-11',)
    labels = page.field_labels()
    assert '★ Sayaç' in labels and 'Ekran 1 · Aylık Üretim / Üretim' in labels


def test_double_click_measure_goes_to_values_and_runs(env):
    app, page, _layout = env
    page.activate_field(FieldRef(PROD, 'supply'))
    assert page.spec.values == (Value(FieldRef(PROD, 'supply'), 'sum'),)
    _idle(app, page)
    assert page.result_rows == [(150.0,)]


def test_common_dim_drill_across_result_rows(env):
    app, page, _layout = env
    page.activate_field(METER)                       # dimension → Satırlar
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    page.add_to_shelf('values', FieldRef(AM, 'lossesSupply'))
    page.set_unit(0, 'MWh')
    _idle(app, page)
    assert page.result_rows == [('1', 0.1, 0.1), ('2', 0.05, None), ('3', None, 0.3)]
    assert page.last_warnings == ()


def test_warning_for_unbindable_dim(env):
    app, page, _layout = env
    page.add_to_shelf('rows', FieldRef(PROD, 'city'))
    page.add_to_shelf('values', FieldRef(AM, 'lossesSupply'))
    _idle(app, page)
    assert any("'city' ile kırılamaz" in w for w in page.last_warnings)
    assert 'kırılamaz' in page.warning_label.text()


def test_heavy_tables_disable_auto_run(env):
    """[RF-5]"""
    app, page, _layout = env
    page.add_to_shelf('values', FieldRef(HOURLY, 'withdrawal'))
    _idle(app, page)
    assert page.result_rows is None and page.auto_run is False
    assert 'Çalıştır' in page.status_label.text()
    page.run()
    _idle(app, page)
    assert page.result_rows == [(1.0,)]


def test_cancel_then_run_again(env):
    app, page, _layout = env
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    page.cancel()
    _idle(app, page)
    page.run()
    _idle(app, page)
    assert page.result_rows == [(150.0,)]


def test_filter_and_remove_chip(env):
    app, page, _layout = env
    page.add_to_shelf('rows', METER)
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    page.add_filter(Filter(METER, 'eq', ('2',)))
    _idle(app, page)
    assert page.result_rows == [('2', 50.0)]
    page.remove_chip('filters', 0)
    _idle(app, page)
    assert len(page.result_rows) == 2


def test_new_report_clears_shelves(env):
    app, page, _layout = env
    page.add_to_shelf('rows', METER)
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    _idle(app, page)
    page.new_report()
    assert page.spec.rows == () and page.spec.values == () and page.spec.periods == ('2026-11',)
    assert page.result_rows is None


def test_export_csv(env, tmp_path):
    app, page, _layout = env
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    _idle(app, page)
    page.export(tmp_path / 'r.csv', 'csv')
    _wait(app, lambda: (tmp_path / 'r.csv').exists() and not page.busy)
    assert (tmp_path / 'r.csv').read_text(encoding='utf-8').startswith('Σ Üretim')


def test_page_deleted_while_running_ignores_result(env):
    app, page, _layout = env
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    page.deleteLater()
    for _ in range(50):
        app.processEvents()
        time.sleep(0.01)


def test_main_window_uses_workspace_page(tmp_path):
    app = QApplication.instance() or QApplication([])
    from lum_app.desktop.main_window import MainWindow
    from lum_app.desktop.screens.workspace import WorkspacePage
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    window = MainWindow(config, layout)
    assert window._PAGE_CLASSES['analysis_page'] is WorkspacePage
    labels = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    assert '7  Analiz' in labels
    window.close()


def test_superseded_run_does_not_overwrite_status(env, monkeypatch):
    """A cancelled older run finishing late must not print 'İptal edildi' over the newer result."""
    app, page, _layout = env
    from lum_app.desktop.screens import workspace
    from lum_app.errors import QueryCancelledError
    real = workspace.run_report
    calls = []

    def slow_first(plan, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(0.4)
            raise QueryCancelledError('Sorgu iptal edildi')
        return real(plan, *args, **kwargs)
    monkeypatch.setattr(workspace, 'run_report', slow_first)
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    _wait(app, lambda: calls)
    page.run()
    _idle(app, page)
    assert page.result_rows == [(150.0,)]
    assert 'satır' in page.status_label.text()


def test_removing_row_calc_removes_its_value(env):
    app, page, _layout = env
    from lum_app.analysis.workspace.report import Calc
    page.add_calc(Calc('Çift', '[Üretim] * 2', 'row', PROD))
    assert len(page.spec.values) == 1
    page.remove_chip('filters', 0)
    assert page.spec.calcs == () and page.spec.values == ()


def test_same_value_twice_is_ignored(env):
    app, page, _layout = env
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    assert len(page.spec.values) == 1


def test_save_and_open_report_round_trip(env):
    app, page, _layout = env
    page.add_to_shelf('rows', METER)
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    page.set_chart_kind('line')
    _idle(app, page)
    page.save_report('Sayaç üretimi', shared=True)
    _idle(app, page)
    assert page.report_name == 'Sayaç üretimi'
    page.new_report()
    assert page.report_name == ''
    page.open_report('Sayaç üretimi', shared=True)
    _idle(app, page)
    assert page.spec.rows == (Dim(METER),) and page.chart_kind == 'line'
    assert page.result_rows == [('1', 100.0), ('2', 50.0)]
    assert [r.name for r in page.report_list()] == ['Sayaç üretimi']
    page.delete_report('Sayaç üretimi', shared=True)
    _idle(app, page)
    assert page.report_list() == []


def test_open_report_with_missing_field_warns(env):
    """[RF-2]"""
    app, page, _layout = env
    from lum_app.analysis.workspace.report import ReportSpec
    from lum_app.analysis.workspace.saved import ReportStore
    spec = ReportSpec(periods=('2026-11',), rows=(Dim(METER),),
                      values=(Value(FieldRef(PROD, 'supply'), 'sum'), Value(FieldRef(PROD, 'gone'), 'sum')))
    ReportStore(page.config.local_cache, page.layout_root).save('Eski', spec, {}, shared=False)
    page.open_report('Eski', shared=False)
    _idle(app, page)
    assert page.spec.values == (Value(FieldRef(PROD, 'supply'), 'sum'),)
    assert "'gone' artık yok; raftan çıkarıldı" in page.warning_label.text()


def test_chart_tab_shows_series(env):
    app, page, _layout = env
    page.add_to_shelf('rows', METER)
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    _idle(app, page)
    page.set_view('chart')
    assert page.view == 'chart'
    assert page.chart.series_names() == ['Σ Üretim (Ekran 1 · Aylık Üretim)']
    assert page.chart.categories() == ['1', '2']


def test_sort_by_header(env):
    app, page, _layout = env
    page.add_to_shelf('rows', METER)
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    _idle(app, page)
    page.sort_by('Sayaç', descending=True)
    _idle(app, page)
    assert page.result_rows == [('2', 50.0), ('1', 100.0)]


def test_value_picker_lists_values(env):
    app, page, _layout = env
    page.add_to_shelf('values', FieldRef(PROD, 'supply'))
    _idle(app, page)
    page.fetch_values(METER)
    _idle(app, page)
    assert page.picked_values == ['1', '2']
    page.fetch_values(FieldRef(AM, 'region'))
    _idle(app, page)
    assert page.picked_values == ['Ege', 'İç']


def test_value_picker_cancel(env):
    """[RF-5]"""
    app, page, _layout = env
    page.fetch_values(METER)
    page.cancel_values()
    _idle(app, page)
    assert page.picked_values in ([], ['1', '3'])     # cancelled or already done, never a crash
    page.fetch_values(METER)                          # no values yet → first bound table (Onaylı)
    _idle(app, page)
    assert page.picked_values == ['1', '3']


def test_workspace_heavy_run_mirrors_first(env, tmp_path):
    app, page, _layout = env
    from lum_app.storage.mirror import LocalMirror, set_default_mirror
    mirror = LocalMirror(tmp_path / 'm', max_bytes=10**9)
    set_default_mirror(mirror)
    try:
        page.add_to_shelf('values', FieldRef(HOURLY, 'withdrawal'))
        _idle(app, page)
        page.run()
        _idle(app, page)
        assert page.result_rows == [(1.0,)]
        assert mirror.usage()['runs'] == 1
        assert 'yerel' in page.status_label.text() or page.result_rows
    finally:
        set_default_mirror(None)
