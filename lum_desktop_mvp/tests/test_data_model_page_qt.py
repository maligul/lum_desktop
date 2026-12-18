"""v0.1.46 Veri Modeli screen (replaces the one-by-one Sütun Sözlüğü form)."""
import time

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.column_dictionary import ColumnDictionaryStore
from lum_app.storage.common_fields import CommonField, FieldPart


def _wait(app, condition, seconds=6):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError('Timed out waiting for data model worker')


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    app = QApplication.instance() or QApplication([])
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = RunStore(layout, 'monthly_summary', '2026-11')
    store.commit_batch(
        {'production': [{'_lum_source_id': 's', 'meterId': 1, 'taxNo': '0123456789',
                         'groupNo': 4, 'supply': 1.5, 'brandNewColumn': 'x'}],
         'consumption': [{'_lum_source_id': 's', 'meterId': 1, 'eic': '40Z000000000001A',
                          'withdrawal': 2.0}]},
        [{'dataset': 'production', 'source_id': 's', 'status': 'success'},
         {'dataset': 'consumption', 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()
    config = AppConfig()
    config.paths.common_root_dir = str(layout.root)
    config.paths.local_cache_dir = str(tmp_path / 'cache')
    from lum_app.desktop.screens.data_model import DataModelPage
    page = DataModelPage(config, layout)
    page._notify = lambda *args: page.notifications.append(args)
    _wait(app, lambda: not page.busy)
    yield app, page, layout
    page.close()


def _open(app, page, group, dataset):
    page.select_table(group, dataset)
    _wait(app, lambda: not page.busy and page.grid.rowCount() > 0)


def _row(page, column):
    for row in range(page.grid.rowCount()):
        if page.grid.item(row, 0).text() == column:
            return row
    raise AssertionError(column)


def test_grid_shows_discovered_columns_with_proposals(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    supply = _row(page, 'supply')
    assert page.grid.item(supply, page.COL['display']).text() == 'Üretim'
    assert page.grid.item(supply, page.COL['unit']).text() == 'kWh'
    assert page.grid.item(supply, page.COL['state']).text() == 'öneri'
    assert page.grid.item(_row(page, 'brandNewColumn'), page.COL['state']).text() == '—'
    assert 'vkn' in page.grid.item(_row(page, 'taxNo'), page.COL['bindings']).text()
    assert page.pending_count() == 0
    assert not ColumnDictionaryStore(layout).path.exists()


def test_accept_and_save_proposals_in_one_operation(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    emitted = []
    page.dictionary_changed.connect(lambda: emitted.append(1))
    page.accept_proposals()
    accepted = page.pending_count()
    assert accepted >= 5                       # meterId, taxNo, groupNo, supply, _lum_* …
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    snapshot = ColumnDictionaryStore(layout).read()
    assert snapshot['revision'] == accepted
    entry = snapshot['entries']['monthly_summary']['production']['groupNo']
    assert entry['bindings'] == [{'field': 'facility_group', 'part': 1, 'rule': ''}]
    assert page.grid.item(_row(page, 'supply'), page.COL['state']).text() == 'kayıtlı'
    assert emitted


def test_pending_edits_survive_table_switch(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    page.set_cell('brandNewColumn', 'display_name', 'Yeni Alan')
    page.set_cell('brandNewColumn', 'role', 'dimension')
    _open(app, page, 'monthly_summary', 'consumption')
    assert page.pending_count() == 1
    _open(app, page, 'monthly_summary', 'production')
    row = _row(page, 'brandNewColumn')
    assert page.grid.item(row, page.COL['display']).text() == 'Yeni Alan'
    assert page.grid.item(row, page.COL['state']).text() == 'değişti'


def test_conflict_keeps_pending_edits(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    page.set_cell('supply', 'display_name', 'Üretim (kWh)')
    ColumnDictionaryStore(layout).upsert('monthly_summary', 'consumption', 'eic',
                                         {'display_name': 'EIC'}, expected_revision=0,
                                         actor='başka')
    page.save()
    _wait(app, lambda: not page.busy and page.notifications)
    assert 'değişti' in page.notifications[-1][1] or 'changed' in page.notifications[-1][1]
    assert page.pending_count() == 1
    page.save()                                # snapshot was reloaded: second try works
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    saved = ColumnDictionaryStore(layout).read()['entries']['monthly_summary']
    assert saved['production']['supply']['display_name'] == 'Üretim (kWh)'
    assert saved['consumption']['eic']['display_name'] == 'EIC'


def test_saved_entry_history_and_undo(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    page.set_cell('supply', 'display_name', 'Üretim X')
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    assert [h['revision'] for h in page.history_for('monthly_summary', 'production', 'supply')] == [1]
    page.undo_revision(1)
    _wait(app, lambda: not page.busy and page.snapshot['revision'] == 2)
    assert 'supply' not in page.snapshot['entries'].get('monthly_summary', {}).get('production', {})
    assert page.grid.item(_row(page, 'supply'), page.COL['state']).text() == 'öneri'


def test_mark_for_removal_is_saved_as_delete(env):
    app, page, layout = env
    ColumnDictionaryStore(layout).upsert('monthly_summary', 'production', 'supply',
                                         {'display_name': 'Eski'}, expected_revision=0)
    page.reload()
    _wait(app, lambda: not page.busy)
    _open(app, page, 'monthly_summary', 'production')
    page.remove_definitions(['supply'])
    assert page.grid.item(_row(page, 'supply'), page.COL['state']).text() == 'kaldırılacak'
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    entries = ColumnDictionaryStore(layout).read()['entries']
    assert 'supply' not in entries.get('monthly_summary', {}).get('production', {})


def test_common_field_add_and_delete(env):
    app, page, layout = env
    page.save_common_field(CommonField('city', 'Şehir', (FieldPart('Şehir', 'text'),)))
    _wait(app, lambda: not page.busy and 'city' in page.common_fields)
    keys = [page.fields_table.item(r, 0).text() for r in range(page.fields_table.rowCount())]
    assert 'city' in keys and 'facility_group' in keys
    page.delete_common_field('city')
    _wait(app, lambda: not page.busy and 'city' not in page.common_fields)


def test_match_check_runs_in_background(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    page.accept_proposals()
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    page.run_rule_agreement('monthly_summary', 'consumption', '2026-11',
                            ('eic', 'eic_to_meter_id'), ('meterId', 'meter_id'))
    _wait(app, lambda: not page.busy and page.last_match_text)
    assert 'aynı 1' in page.last_match_text


def test_main_window_has_lazy_data_model_page(tmp_path):
    from lum_app.desktop.main_window import MainWindow
    from lum_app.desktop.screens.data_model import DataModelPage
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    window = MainWindow(config, RootLayout(tmp_path))
    assert 'column_dictionary_page' not in window._page_instances
    names = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    assert any('Veri Modeli' in name for name in names)
    assert isinstance(window.column_dictionary_page, DataModelPage)
    window.close()


def test_late_worker_result_after_page_deleted_is_ignored(tmp_path, monkeypatch):
    import sys
    import threading
    hooked = []
    monkeypatch.setattr(sys, 'excepthook', lambda *exc: hooked.append(exc))
    from lum_app.desktop.screens.data_model import DataModelPage
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    page = DataModelPage(config, RootLayout(tmp_path))
    _wait(app, lambda: not page.busy)
    release = threading.Event()
    errors = []
    page._failed = lambda text: errors.append(text)
    page._start(lambda: release.wait(5) and 'done', page._show_match)
    page.deleteLater()
    app.processEvents()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    release.set()
    time.sleep(0.2)
    for _ in range(20):
        app.processEvents()
        time.sleep(0.01)
    assert not errors
    assert not hooked, hooked


def test_page_deleted_before_first_reload_does_not_crash(tmp_path, monkeypatch):
    import sys
    from PySide6.QtCore import QCoreApplication, QEvent
    from lum_app.desktop.screens.data_model import DataModelPage
    hooked = []
    monkeypatch.setattr(sys, 'excepthook', lambda *exc: hooked.append(exc))
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    page = DataModelPage(config, RootLayout(tmp_path))
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    for _ in range(20):
        app.processEvents()
        time.sleep(0.01)
    assert not hooked, hooked


def test_user_edits_through_grid_widgets(env, monkeypatch):
    import sys
    hooked = []
    monkeypatch.setattr(sys, 'excepthook', lambda *exc: hooked.append(exc))
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    row = _row(page, 'brandNewColumn')
    combo = page.grid.cellWidget(row, page.COL['role'])
    combo.setCurrentIndex(combo.findData('measure'))          # user picks from the list
    for _ in range(10):
        app.processEvents()
    row = _row(page, 'brandNewColumn')
    page.grid.item(row, page.COL['display']).setText('Elle Yazılan')   # user types
    for _ in range(10):
        app.processEvents()
    row = _row(page, 'brandNewColumn')
    assert page.grid.item(row, page.COL['display']).text() == 'Elle Yazılan'
    assert page.grid.cellWidget(row, page.COL['role']).currentData() == 'measure'
    assert page.grid.item(row, page.COL['state']).text() == 'değişti'
    assert page.pending_count() == 1
    assert not hooked, hooked


def test_mouse_wheel_over_grid_combo_does_not_change_value(env):
    """17.12 report: scrolling the grid changed roles/aggregations under the cursor."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    app, page, _layout = env
    _open(app, page, 'monthly_summary', 'production')
    row = _row(page, 'supply')
    for key in ('role', 'semantic', 'aggregation'):
        combo = page.grid.cellWidget(row, page.COL[key])
        before = combo.currentIndex()
        for delta in (-120, 120, -120):
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, delta),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(combo, event)
        app.processEvents()
        assert page.grid.cellWidget(row, page.COL[key]).currentIndex() == before, key
    assert page.pending_count() == 0


def test_accept_proposal_restores_row_marked_for_removal(env):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    page.set_cell('supply', 'role', 'time')
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    page.remove_definitions(['supply'])
    assert page.accept_proposals(['supply']) == 1
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    saved = ColumnDictionaryStore(layout).read()['entries']['monthly_summary']['production']['supply']
    assert saved['role'] == 'measure'


def test_match_result_kept_when_dialog_closed(env, monkeypatch):
    app, page, layout = env
    _open(app, page, 'monthly_summary', 'production')
    page.accept_proposals()
    page.save()
    _wait(app, lambda: not page.busy and page.pending_count() == 0)
    assert not page.last_match_button.isEnabled()
    page.run_rule_agreement('monthly_summary', 'consumption', '2026-11',
                            ('eic', 'eic_to_meter_id'), ('meterId', 'meter_id'))
    _wait(app, lambda: not page.busy and page.last_match_text)
    assert page.status_label.text().startswith('Eşleşme kontrolü tamamlandı: ')
    assert 'aynı 1' in page.status_label.text()
    assert page.last_match_button.isEnabled()
    shown = []
    monkeypatch.setattr('lum_app.desktop.screens.data_model.QMessageBox.information',
                        lambda parent, title, text: shown.append(text))
    page.last_match_button.click()
    assert shown == [page.last_match_text]


def test_meter_card_dialog_saves_order(env):
    app, page, layout = env
    from lum_app.storage.common_fields import CommonFieldStore
    page.save_meter_cards([('monthly_summary', 'production'), ('monthly_summary', 'consumption')])
    _wait(app, lambda: not page.busy)
    store = CommonFieldStore(layout)
    assert store.meter_cards(store.read()) == [('monthly_summary', 'production'),
                                               ('monthly_summary', 'consumption')]
    assert page.meter_cards_button.text() == 'Sayaç kartı…'


def test_meter_card_dialog_order_and_checks(env):
    from lum_app.desktop.data_model_dialogs import MeterCardDialog
    dialog = MeterCardDialog([('a', 'b', 'AB'), ('c', 'd', 'CD'), ('e', 'f', 'EF')],
                             [('c', 'd'), ('a', 'b')])
    assert dialog.tables() == [('c', 'd'), ('a', 'b')]
    dialog.list.setCurrentRow(1)
    dialog._move(-1)
    assert dialog.tables() == [('a', 'b'), ('c', 'd')]
