"""v0.1.49 T5: 8 Risk Analizi page (offscreen)."""
import time

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from lum_app.storage.column_dictionary import ColumnDictionaryStore
from test_risk_features import A, _snapshot, env as features_env  # noqa: F401


def _wait(app, condition, seconds=20):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError('timeout')


@pytest.fixture
def env(features_env, tmp_path):
    app = QApplication.instance() or QApplication([])
    layout = features_env['layout']
    changes = [(g, d, c, {k: v for k, v in e.items() if k != 'data_type'})
               for g, ds in _snapshot()['entries'].items() for d, cols in ds.items() for c, e in cols.items()]
    ColumnDictionaryStore(layout).upsert_many(changes, expected_revision=0)
    config = features_env['config']
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    config.risk.night_min_hours = 1
    from lum_app.desktop.screens.risk import RiskPage
    page = RiskPage(config, layout)
    _wait(app, lambda: page.ready)
    yield app, page
    page.cancel()
    page.close()


def _run(app, page):
    page.run()
    _wait(app, lambda: not page.busy)


def test_page_runs_and_lists_facilities(env):
    app, page = env
    assert page.periods() == ['2026-11', '2026-10']
    page.set_range('2026-11', '2026-11')
    page.set_kinds(('production',))
    _run(app, page)
    assert page.current.status == 'tamam'
    meters = [r['meter'] for r in page.risk_rows]
    assert meters[0] == A and page.risk_table.rowCount() == 2
    assert 'K1' in page.risk_table.item(0, page.RISK_HEADERS.index('Tetiklenen')).text()


def test_page_reason_pane_and_chart(env):
    app, page = env
    page.set_range('2026-11', '2026-11')
    page.set_kinds(('production',))
    _run(app, page)
    page.select_facility('production', A)
    _wait(app, lambda: page.chart.series_names())
    assert 'K1: Gece 22–05 arası 1 saat veriş' in page.detail.toPlainText()
    assert page.chart.categories() == ['2026-11']


def test_page_excel_export(env, tmp_path):
    app, page = env
    page.set_range('2026-11', '2026-11')
    _run(app, page)
    page.export_excel(tmp_path / 'r.xlsx')
    _wait(app, lambda: not page.busy)
    assert (tmp_path / 'r.xlsx').stat().st_size > 1000


def test_page_reopens_previous_result(env):
    app, page = env
    page.set_range('2026-11', '2026-11')
    _run(app, page)
    first = page.current.result_id
    page.clear_result()
    assert page.risk_rows == []
    page.open_result(first)
    _wait(app, lambda: not page.busy)
    assert page.current.result_id == first and page.risk_rows
    assert [r.result_id for r in page.previous_runs()] == [first]


def test_weights_spinbox_ignores_wheel_and_changes_settings(env):
    app, page = env
    spin = page.weight_spin('K1')
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    before = spin.value()
    QApplication.sendEvent(spin, QWheelEvent(QPointF(2, 2), QPointF(2, 2), QPoint(0, 0), QPoint(0, 120),
                                             Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    assert spin.value() == before
    spin.setValue(7)
    assert page.run_settings().weights['K1'] == 7.0


def test_main_window_has_risk_page(tmp_path):
    app = QApplication.instance() or QApplication([])
    from lum_app.config import AppConfig
    from lum_app.desktop.main_window import MainWindow
    from lum_app.desktop.screens.risk import RiskPage
    from lum_app.paths import RootLayout
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    window = MainWindow(config, layout)
    assert window._PAGE_CLASSES['risk_page'] is RiskPage
    labels = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    assert labels.index('8  Risk Analizi') == labels.index('7  Analiz') + 1
    window.close()


def test_page_scope_combo(env):
    app, page = env
    page.set_range('2026-11', '2026-11')
    page.set_kinds(('production',))
    page.set_scope('land')
    _run(app, page)
    assert page.current.scope == 'land'
    assert [r['meter'] for r in page.risk_rows] == ['77']
    assert page.risk_rows[0]['facility_class'] == 'arazi'
    assert 'arazi' in page.risk_table.item(0, page.RISK_HEADERS.index('Sınıf')).text()


def test_page_source_combo_forces_roof(env):
    app, page = env
    page.set_scope('land')
    page.set_source('approved')
    assert page.scope_box.currentData() == 'roof' and not page.scope_box.isEnabled()
    page.set_source('lum')
    assert page.scope_box.isEnabled()


def test_labels_say_sehir_and_dagitim_bolgesi():
    """22.12: 'bölge' = okuyan kurum (dağıtım bölgesi); Ekran 2 `region` (TR1) is not shown."""
    from lum_app.desktop.screens.risk import RiskPage
    from lum_app.risk.report import HEADERS, HIDDEN_COLUMNS
    assert 'region' not in RiskPage.RISK_COLUMNS and 'city' in RiskPage.RISK_COLUMNS
    assert 'Şehir' in RiskPage.RISK_HEADERS and 'Bölge' not in RiskPage.RISK_HEADERS
    # 23.12 (v0.1.54): the distribution region is its own column (OSB / BÖLGE MÜDÜRLÜĞÜ under their ED)
    assert 'Dağıtım Bölgesi (ED)' in RiskPage.RISK_HEADERS and 'Okuyan Kurum' in RiskPage.RISK_HEADERS
    assert HEADERS['reading_company_name'] == 'Okuyan Kurum'
    assert HEADERS['distribution_region'] == 'Dağıtım Bölgesi (ED)'
    assert 'region' in HIDDEN_COLUMNS


def test_page_comparison_tab(env):
    app, page = env
    titles = [page.tabs.tabText(i) for i in range(page.tabs.count())]
    assert 'Usulsüzlük karşılaştırması' in titles
    checks = [page.checks_table.item(r, 0).text() for r in range(page.checks_table.rowCount())]
    assert 'K5 Usulsüzlük benzerliği' in checks and 'K6 Isolation Forest' in checks
    page.set_range('2026-11', '2026-11')
    _run(app, page)
    assert 'usulsüzlük kaydı yok' in page.comparison_label.text().lower()


def test_page_rescore_button(env):
    app, page = env
    page.set_range('2026-11', '2026-11')
    assert not page.rescore_button.isEnabled()
    _run(app, page)
    assert page.rescore_button.isEnabled()
    for key in ('K1', 'K2', 'K3', 'K4', 'K5', 'K6', 'K8', 'K9'):
        page.weight_spin(key).setValue(0)
    page.rescore()
    _wait(app, lambda: not page.busy)
    assert page.current.settings['weights']['K1'] == 0.0
    assert all(r['risk'] == 0 for r in page.risk_rows)
    assert 'yeniden skorlandı' in page.status_label.text()


# ------------------------------------------------------------------ v0.1.53 T3

def test_dialog_has_new_fields_percent(env):
    from lum_app.config import RiskConfig
    from lum_app.desktop.screens.risk import ThresholdDialog
    dialog = ThresholdDialog(RiskConfig())
    for name in ('k2_min_deviation', 'k4_min_deviation', 'power_over_tolerance', 'k9_over_hours',
                 'k9_cap_hours', 'k10_min_deviation', 'k10_min_correlation', 'k10_min_reference',
                 'k5_similarity_min', 'k5_min_signatures', 'if_contamination', 'if_min_rows'):
        assert name in dialog.inputs
    assert dialog.inputs['k10_min_deviation'][0].value() == 30          # shown as %
    assert dialog.inputs['k2_min_deviation'][0].value() == 0
    dialog.inputs['k2_min_deviation'][0].setValue(15)
    values = dialog.values()
    assert values['k2_min_deviation'] == pytest.approx(0.15) and values['k10_min_deviation'] == pytest.approx(0.3)


def test_filter_findings_and_risk_by_deviation(env):
    from lum_app.risk.run import RiskRun
    _app, page = env
    finding = {'kind': 'production', 'period': '2026-11', 'score': 0.6, 'triggered': True, 'reason': 'r',
               'peer_group': None}
    tables = {
        'risk': [{'kind': 'production', 'meter': m, 'risk': 40} for m in ('a', 'b', 'c')],
        'findings': [{**finding, 'meter': 'a', 'check': 'K2', 'deviation': 0.18},
                     {**finding, 'meter': 'b', 'check': 'K2', 'deviation': -0.35},
                     {**finding, 'meter': 'c', 'check': 'K8', 'deviation': None}]}
    page._apply(RiskRun('x', ('production',), ('2026-11',)), tables)
    assert page.findings_table.rowCount() == 3 and page.risk_table.rowCount() == 3
    page.deviation_check.setCurrentText('K2')
    page.deviation_min.setValue(30)
    assert page.findings_table.rowCount() == 1 and page.risk_table.rowCount() == 1
    assert page.risk_table.item(0, page.RISK_COLUMNS.index('meter')).text() == 'b'
    page.deviation_check.setCurrentText('Tümü')
    page.deviation_min.setValue(0)
    assert page.findings_table.rowCount() == 3 and page.risk_table.rowCount() == 3


def test_deviation_filter_disabled_for_old_results(env):
    from lum_app.risk.run import RiskRun
    _app, page = env
    page._apply(RiskRun('x', ('production',), ('2026-11',)),
                {'findings': [{'kind': 'production', 'meter': 'a', 'check': 'K2', 'period': '2026-11'}]})
    assert not page.deviation_min.isEnabled()


def test_dialog_k10_reference_choice(env):
    from lum_app.config import RiskConfig
    from lum_app.desktop.screens.risk import ThresholdDialog
    dialog = ThresholdDialog(RiskConfig())
    box, _kind = dialog.inputs['k10_roof_reference']
    assert box.currentText() == 'Arazi profili (çatı ↔ arazi)'
    box.setCurrentText('Çatı profili (çatı ↔ çatı)')
    assert dialog.values()['k10_roof_reference'] == 'roof'
