"""v0.1.44: Ekran 1 'Tüketim seçtim, Üretim görünüyor' gösterim hatası."""
import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from conftest import warm_gui_catalog
from lum_app.config import AppConfig
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout


@pytest.fixture
def page(tmp_path, wait_for_qt):
    QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = RunStore(layout, 'monthly_summary', '2026-11')
    store.commit_batch(
        {'production': [{'meterId': 1, 'kind': 'URETIM'}],
         'consumption': [{'meterId': 2, 'kind': 'TUKETIM'}, {'meterId': 3, 'kind': 'TUKETIM'}]},
        [{'dataset': 'production', 'source_id': '1', 'status': 'success', 'row_count': 1},
         {'dataset': 'consumption', 'source_id': '1', 'status': 'success', 'row_count': 2}])
    store.finish()
    warm_gui_catalog(layout)
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    from lum_app.desktop.screens.monthly_summary import MonthlySummaryPage
    widget = MonthlySummaryPage(config, layout)
    yield widget
    widget.close()


def _select(widget, dataset, wait_for_qt):
    widget.dataset_combo.setCurrentIndex(widget.dataset_combo.findData(dataset))
    wait_for_qt(lambda: widget.schema_ready, timeout=10)


def _query(widget, wait_for_qt):
    widget.query(reset_offset=True)
    wait_for_qt(lambda: not widget.busy and widget.model.result is not None, timeout=10)


def _kinds(widget):
    result = widget.model.result
    names = [column.name for column in result.columns]
    return {row[names.index('kind')] for row in result.rows}


def test_switching_dataset_clears_previous_rows(page, wait_for_qt):
    _select(page, 'production', wait_for_qt)
    _query(page, wait_for_qt)
    assert _kinds(page) == {'URETIM'}
    page.dataset_combo.setCurrentIndex(page.dataset_combo.findData('consumption'))
    # Eski Üretim satırları yeni seçim altında görünmeye devam etmemeli.
    assert page.model.rowCount() == 0
    assert 'Üretim' not in page.shown_label.text()


def test_query_after_switch_shows_new_dataset_and_says_which(page, wait_for_qt):
    _select(page, 'production', wait_for_qt)
    _query(page, wait_for_qt)
    assert 'Üretim' in page.shown_label.text()
    _select(page, 'consumption', wait_for_qt)
    _query(page, wait_for_qt)
    assert _kinds(page) == {'TUKETIM'}
    assert 'Tüketim' in page.shown_label.text()
    assert '2026-11' in page.shown_label.text()


def test_source_factory_pins_selection_on_gui_thread(page, wait_for_qt):
    _select(page, 'production', wait_for_qt)
    build = page.source_sql_factory()
    # Seçim sonradan değişse de, iş parçacığı başlatıldığı andaki seçimi kurmalı.
    page.dataset_combo.setCurrentIndex(page.dataset_combo.findData('consumption'))
    sql = build()
    assert 'production' in sql and 'consumption' not in sql


def test_late_result_of_old_selection_is_dropped(page, wait_for_qt, monkeypatch):
    _select(page, 'production', wait_for_qt)
    queued = []
    monkeypatch.setattr(page, '_start_worker', queued.append)
    page.query(reset_offset=True)
    production_worker = queued.pop()
    monkeypatch.undo()
    _select(page, 'consumption', wait_for_qt)
    payload = production_worker.function()
    page._query_succeeded(payload)          # geç gelen Üretim sonucu
    assert page.model.rowCount() == 0
    assert not page.busy
