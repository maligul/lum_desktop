"""v0.1.42 D2a: analysis screen end to end (offscreen)."""
from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip('PySide6')
duckdb = pytest.importorskip('duckdb')
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from lum_app.analysis.spec import (  # noqa: E402
    AnalysisSpec, CalcColumn, JoinStep, KeyPair, Measure, SourceSpec, TableSpec,
)
from lum_app.config import AppConfig, PathsConfig  # noqa: E402
from lum_app.desktop.analysis_dialogs import FormulaDialog  # noqa: E402
from lum_app.desktop.screens import analysis as module  # noqa: E402
from lum_app.errors import QueryCancelledError  # noqa: E402
from lum_app.etl.run_store import RunStore  # noqa: E402
from lum_app.paths import RootLayout  # noqa: E402
from lum_app.storage import catalog as catalog_module  # noqa: E402
from lum_app.storage.catalog import RunCatalog  # noqa: E402
from lum_app.storage.query import ColumnInfo  # noqa: E402


def _hourly(layout, period, values):
    store = RunStore(layout, 'hourly_detail', period, parameters={'demo': True})
    rows = [{'_lum_source_id': f'{m}', 'meterId': m, 'date': f'{period}-01T{h:02d}:00:00+03:00',
             'production': v} for m, h, v in values]
    store.commit_batch({'production': rows},
                       [{'dataset': 'production', 'source_id': str(m), 'status': 'success'}
                        for m in {m for m, _, _ in values}], batch_name='b')
    store.finish()


@pytest.fixture
def page(tmp_path, wait_for_qt):
    app = QApplication.instance() or QApplication([])
    catalog_module.reset_manifest_cache()
    RunCatalog.reset_background_state()
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    _hourly(layout, '2026-08', [(1, 0, 10.0), (1, 1, 20.0), (2, 0, 5.0), (2, 1, 500.0)])
    _hourly(layout, '2026-09', [(1, 0, 7.0)])
    from conftest import warm_gui_catalog
    warm_gui_catalog(layout)
    config = AppConfig(paths=PathsConfig(common_root_dir=str(layout.root),
                                         local_cache_dir=str(tmp_path / 'cache')))
    widget = module.AnalysisPage(config, layout)
    yield widget
    widget.thread_pool.waitForDone(10000)
    widget.close()
    app.processEvents()
    RunCatalog.reset_background_state()


def _select(page, wait_for_qt, periods=('2026-08',)):
    page._set_tables([TableSpec('A', SourceSpec('dataset', 'hourly_detail', 'production', periods))], [])
    page._load_base_columns()
    wait_for_qt(lambda: page._base_columns, timeout=10)


def _run(page, wait_for_qt):
    page.run_analysis()
    wait_for_qt(lambda: not page.running, timeout=20)
    wait_for_qt(lambda: page.model.result is not None and not page.busy, timeout=20)
    return page.model.result


def test_sources_listed_and_table_dialog_defaults_to_newest_period(page):
    from lum_app.desktop.analysis_dialogs import TableDialog
    labels = [o.label for o in page._source_options]
    assert any('Saatlik Detay' in label and 'Üretim' in label for label in labels)
    dialog = TableDialog(page._source_options, page._periods_for, None, 'A')
    dialog.source_combo.setCurrentIndex(dialog.source_combo.findData('dataset|hourly_detail|production'))
    assert dialog.table().source.periods == ('2026-09',)
    dialog.deleteLater()


def test_run_group_formula_and_result_table(page, wait_for_qt):
    _select(page, wait_for_qt, ('2026-08', '2026-09'))
    page._calcs = [CalcColumn('Saat', 'SAAT([date])')]
    page.row_filter_edit.setText('[production] < 100')
    page._group_by = ['meterId']
    page._measures = [Measure('production', 'sum'), Measure('', 'rows')]
    page._post_calcs = [CalcColumn('Ortalama', '[Toplam production] / [Satır sayısı]')]
    page._refresh_lists()
    result = _run(page, wait_for_qt)
    assert [c.name for c in result.columns] == ['meterId', 'Toplam production', 'Satır sayısı', 'Ortalama']
    assert result.rows == ((1, 37.0, 3, pytest.approx(37 / 3)), (2, 5.0, 1, 5.0))
    assert '2 satır' in page.run_status.text()
    assert page.csv_button.isEnabled() and page.parquet_button.isEnabled()
    page._load_base_columns()                      # background reload: definition unchanged
    page.thread_pool.waitForDone(5000)
    QApplication.instance().processEvents()
    assert '2 satır' in page.run_status.text()
    page.row_filter_edit.setText('[production] < 50')
    page._mark_dirty()
    assert 'Tanım değişti' in page.run_status.text()


def test_pivot_and_csv_export(page, wait_for_qt, tmp_path, monkeypatch):
    _select(page, wait_for_qt)
    page._calcs = [CalcColumn('Saat', 'SAAT([date])')]
    page._group_by = ['meterId']
    page._measures = [Measure('production', 'sum')]
    page._refresh_lists()
    page.pivot_combo.setCurrentIndex(page.pivot_combo.findData('Saat'))
    result = _run(page, wait_for_qt)
    assert [c.name for c in result.columns] == ['meterId', '0', '1']
    out = tmp_path / 'pivot.csv'
    monkeypatch.setattr(module.QFileDialog, 'getSaveFileName', lambda *a, **k: (str(out), ''))
    shown = []
    monkeypatch.setattr(module.QMessageBox, 'information', lambda *a, **k: shown.append(a))
    page.export_file('csv')
    wait_for_qt(lambda: shown, timeout=10)
    assert out.read_text(encoding='utf-8').splitlines() == ['meterId,0,1', '1,10.0,20.0', '2,5.0,500.0']


def test_outlier_filter_on_hourly_rows(page, wait_for_qt):
    _select(page, wait_for_qt)
    page._calcs = [CalcColumn('z', 'ZSKOR([production])')]
    page.row_filter_edit.setText('[z] > 1')
    page._refresh_lists()
    result = _run(page, wait_for_qt)
    names = [c.name for c in result.columns]
    assert [row[names.index('production')] for row in result.rows] == [500.0]


def test_formula_error_is_reported_without_crash(page, wait_for_qt, monkeypatch):
    _select(page, wait_for_qt)
    page._calcs = [CalcColumn('x', '[yok] + 1')]
    warnings = []
    monkeypatch.setattr(module.QMessageBox, 'warning', lambda *a, **k: warnings.append(a[2]))
    page.run_analysis()
    wait_for_qt(lambda: not page.running, timeout=10)
    assert warnings and 'Bilinmeyen sütun' in warnings[0]
    assert page.run_button.isEnabled() and not page.busy


def test_cancel_stops_running_analysis(page, wait_for_qt, monkeypatch):
    _select(page, wait_for_qt)
    started = threading.Event()

    def slow_materialize(engine, sql, cache, *, cancel=None, keep=8):
        started.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if cancel.cancelled:
                raise QueryCancelledError('iptal')
            time.sleep(0.02)
        raise AssertionError('not cancelled')
    monkeypatch.setattr(module.pipeline, 'materialize', slow_materialize)
    page.run_analysis()
    assert started.wait(10)
    assert page.cancel_run_button.isEnabled()
    page.cancel_run()
    wait_for_qt(lambda: not page.running, timeout=10)
    assert 'iptal' in page.run_status.text().lower()


def test_save_open_round_trip(page, wait_for_qt, monkeypatch):
    _select(page, wait_for_qt)
    page._group_by = ['meterId']
    page._measures = [Measure('production', 'max', 'Tepe')]
    page._refresh_lists()
    spec = page.current_spec()
    page.templates.save('Tepe üretim', spec, shared=True)
    page.new_analysis()
    assert page.current_spec().group_by == ()
    page.apply_spec(page.templates.load('Tepe üretim', shared=True), 'Tepe üretim')
    assert page.current_spec() == spec
    assert page.view_scope() == 'AnalysisPage:Tepe üretim'


def test_formula_dialog_inserts_column_and_validates(page):
    columns = (ColumnInfo('production', 'DOUBLE'), ColumnInfo('a]b', 'BIGINT'))
    dialog = FormulaDialog(columns, {}, title='T', name='')
    dialog._insert_column(dialog.column_list.item(1))
    dialog._insert(' + 1')
    assert dialog.formula() == '[a]]b] + 1'
    assert dialog.validate() and 'sayı' in dialog.status.text()
    dialog.formula_edit.setPlainText('EĞER([production] > 0, 1, 0)')
    assert not dialog.validate() and ';' in dialog.status.text()
    dialog.deleteLater()


def test_main_window_lists_analysis_screen(tmp_path):
    from lum_app.desktop.main_window import MainWindow
    layout = RootLayout(tmp_path / 'x')
    layout.ensure()
    window = MainWindow(AppConfig(paths=PathsConfig(common_root_dir=str(layout.root))), layout)
    labels = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    assert '7  Analiz ve Raporlama' in labels
    window.close()


def test_two_period_join_in_screen_flags_hourly_fan_out(page, wait_for_qt, monkeypatch):
    # Joining hourly rows of two months on meterId alone repeats the September
    # row for every August hour: the audit must catch it and the user decides.
    tables = [TableSpec('Ağu', SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08',))),
              TableSpec('Eyl', SourceSpec('dataset', 'hourly_detail', 'production', ('2026-09',)))]
    joins = [JoinStep('Eyl', 'left', [KeyPair('Ağu.meterId', 'meterId', 'number')])]
    page._set_tables(tables, joins)
    page._load_base_columns()
    wait_for_qt(lambda: page._base_columns, timeout=10)
    assert 'Eyl.production' in [c.name for c in page._base_columns]
    page._group_by = ['Ağu.meterId']
    page._measures = [Measure('Ağu.production', 'sum'), Measure('Eyl.production', 'sum')]
    page._refresh_lists()
    asked = []
    monkeypatch.setattr(module.QMessageBox, 'question',
                        lambda *a, **k: asked.append(a[2]) or module.QMessageBox.Yes)
    result = _run(page, wait_for_qt)
    assert asked and 'Eyl satırları çoğalır' in asked[0]
    assert result.rows == ((1, 30.0, 14.0), (2, 505.0, None))   # 7.0 counted twice: confirmed
    assert page.audit_button.isEnabled()


def test_duplicate_keys_ask_then_remember_confirmation(page, wait_for_qt, monkeypatch):
    tables = [TableSpec('Ağu', SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08',))),
              TableSpec('Eyl', SourceSpec('dataset', 'hourly_detail', 'production', ('2026-08',)))]
    joins = [JoinStep('Eyl', 'inner', [KeyPair('Ağu.meterId', 'meterId', 'number')])]   # 2×2 per meter
    page._set_tables(tables, joins)
    asked = []
    monkeypatch.setattr(module.QMessageBox, 'question',
                        lambda *a, **k: asked.append(a[2]) or module.QMessageBox.Yes)
    result = _run(page, wait_for_qt)
    assert asked and 'tekrar' in asked[0]
    assert page.current_spec().joins[0].allow_duplicates is True
    assert len(result.rows) == 8 or result.total_rows == 8


def test_publish_from_screen(page, wait_for_qt, monkeypatch):
    _select(page, wait_for_qt)
    page._group_by = ['meterId']
    page._measures = [Measure('production', 'sum')]
    page._refresh_lists()
    _run(page, wait_for_qt)

    class Accept(module.PublishDialog):
        def exec(self):
            self.topic_combo.setCurrentText('Kayıp')
            self.name_edit.setText('Sayaç toplamı')
            return module.QDialog.Accepted
    monkeypatch.setattr(module, 'PublishDialog', Accept)
    shown = []
    monkeypatch.setattr(module.QMessageBox, 'information', lambda *a, **k: shown.append(a[2]))
    page.publish()
    wait_for_qt(lambda: shown, timeout=10)
    out = page.layout.root / 'yayin' / 'Kayıp' / 'Sayaç toplamı.csv'
    assert out.read_text(encoding='utf-8').splitlines()[0] == 'meterId,Toplam production'
    assert (out.with_suffix('.json')).is_file()


def test_join_dialog_suggests_number_rule_for_mixed_types(page):
    from lum_app.desktop.analysis_dialogs import JoinDialog
    left = [ColumnInfo('Özet.meterId', 'BIGINT')]
    tables = {'Sayaç': (ColumnInfo('meterId', 'VARCHAR'), ColumnInfo('supply', 'DOUBLE'))}
    dialog = JoinDialog(left, tables, None)
    step = dialog.step()
    assert step.right == 'Sayaç' and step.how == 'inner'
    assert step.keys == (KeyPair('Özet.meterId', 'meterId', 'number'),)
    dialog.deleteLater()


def test_preset_without_data_explains_and_keeps_state(page, monkeypatch):
    shown = []
    monkeypatch.setattr(module.QMessageBox, 'information', lambda *a, **k: shown.append(a[2]))
    page.open_preset('4+5 Saatlik Tüketim ⟷ Onaylı Sayaç Saatlik (EIC + saat)')
    assert shown and 'ortak dönem' in shown[0]
    assert page.current_spec().tables == ()
