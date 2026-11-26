"""Run selector labels are local display data; their UserRole stays the technical ID."""
from types import SimpleNamespace

import pytest

from lum_app.temporal import format_run_time
from lum_app.desktop.run_labels import labels_for_runs


def _run(run_id, stamp, status='Tamamlandı'):
    return SimpleNamespace(run_id=run_id, extracted_at=stamp,
        label=f'{format_run_time(stamp, run_id)} — {status}')


def test_colliding_run_minutes_get_unique_visible_suffixes_with_state():
    first = _run('r-20260924T140930-e2d4128c', '2026-09-24T14:09:30+03:00')
    second = _run('r-20260924T140945-7aa91b0f', '2026-09-24T14:09:45+03:00',
                  'Başarısız (2 kayıtlı hata)')
    third = _run('r-20260924T141945-c3980fe2', '2026-09-24T14:19:45+03:00')
    labels = labels_for_runs([first, second, third])
    assert labels[first.run_id] == '24.09.2026 - 14.09 · e2d4128c — Tamamlandı'
    assert labels[second.run_id] == (
        '24.09.2026 - 14.09 · 7aa91b0f — Başarısız (2 kayıtlı hata)'
    )
    assert labels[third.run_id] == '24.09.2026 - 14.19 — Tamamlandı'


def test_invalid_manifest_timestamp_falls_back_to_run_id():
    run = _run('r-20260924T140930-e2d4128c', 'invalid')
    assert labels_for_runs([run])[run.run_id] == '24.09.2026 - 14.09 — Tamamlandı'


def test_same_suffix_does_not_create_duplicate_combobox_label():
    first = _run('r-20260924T140930-deadbeef', '')
    second = _run('r-20260924T140945-deadbeef', '')
    labels = labels_for_runs([first, second])
    assert labels[first.run_id] != labels[second.run_id]


def test_real_runinfo_label_uses_localized_datetime(tmp_path):
    pytest.importorskip('duckdb')
    from lum_app.storage.catalog import RunInfo

    run = RunInfo.from_manifest(tmp_path / 'run.json', {
        'run_id': 'r-20260924T140930-e2d4128c', 'group': 'monthly_summary',
        'period': '2026-09', 'status': 'success',
        'extracted_at': '2026-09-24T11:09:30Z',
    })
    assert run.label == '24.09.2026 - 14.09 — Tamamlandı'


def test_qt_combobox_keeps_run_id_and_copy_action():
    QtWidgets = pytest.importorskip('PySide6.QtWidgets')
    from PySide6.QtCore import Qt
    from lum_app.desktop.run_labels import (
        add_run_item, copy_selected_run_id, enable_run_id_copy_menu,
    )
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    combo = QtWidgets.QComboBox()
    run = _run('r-20260924T140930-e2d4128c', '2026-09-24T11:09:30Z')
    add_run_item(combo, run, label=labels_for_runs([run])[run.run_id])
    enable_run_id_copy_menu(combo)
    enable_run_id_copy_menu(combo)
    assert combo.itemText(0) == '24.09.2026 - 14.09 — Tamamlandı'
    assert combo.currentData() == run.run_id
    assert combo.itemData(0, Qt.ToolTipRole) == run.run_id
    copy_selected_run_id(combo)
    assert app.clipboard().text() == run.run_id
    combo.close()


def test_all_screen_selectors_maintain_technical_run_id(tmp_path, wait_for_qt):
    pytest.importorskip('duckdb')
    QtWidgets = pytest.importorskip('PySide6.QtWidgets')
    import json
    from PySide6.QtCore import Qt
    from lum_app.config import AppConfig
    from lum_app.paths import RootLayout
    from lum_app.desktop.screens.monthly_summary import MonthlySummaryPage
    from lum_app.desktop.screens.approved_meter import ApprovedMeterPage
    from lum_app.desktop.screens.merged import MergedPage
    from lum_app.desktop.screens.hourly_detail import HourlyProductionPage
    from lum_app.desktop.screens.errors import ErrorLogPage

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    ids = {}
    for group in ('monthly_summary', 'approved_meter', 'hourly_detail'):
        run_id = f'r-20260924T140930-{group}'
        ids[group] = run_id
        datasets = {'production': {'files': ['dummy.parquet'], 'rows': 1}}
        if group == 'approved_meter':
            datasets = {'approved_meter': {'files': ['dummy.parquet'], 'rows': 1}}
        if group == 'monthly_summary':
            datasets['errors'] = {'files': ['dummy-errors.parquet'], 'rows': 1}
        layout.run_manifest_path(run_id).write_text(json.dumps({
            'run_id': run_id, 'group': group, 'period': '2026-09',
            'status': 'success', 'extracted_at': '2026-09-24T11:09:30Z',
            'error_count': 1 if group == 'monthly_summary' else 0,
            'datasets': datasets,
        }), encoding='utf-8')
    from conftest import warm_gui_catalog
    warm_gui_catalog(layout)
    pages = [
        MonthlySummaryPage(AppConfig(), layout), ApprovedMeterPage(AppConfig(), layout),
        MergedPage(AppConfig(), layout), HourlyProductionPage(AppConfig(), layout),
        ErrorLogPage(AppConfig(), layout),
    ]
    wait_for_qt(lambda: not pages[1]._catalog_loading)
    for page in pages:
        if hasattr(page, "schema_timer"):
            page.schema_timer.stop()
    errors = pages[-1]
    errors.group_combo.setCurrentIndex(errors.group_combo.findData('monthly_summary'))
    try:
        for page, attr in zip(pages,
                ('snapshot_combo', 'snapshot_combo', 'summary_run_combo', 'view_combo', 'run_combo')):
            combo = getattr(page, attr)
            matches = [i for i in range(combo.count()) if str(combo.itemData(i)).startswith('r-')]
            assert matches, type(page).__name__
            idx = matches[0]
            assert '24.09.2026 - 14.09' in combo.itemText(idx)
            assert str(combo.itemData(idx)) in ids.values()
            assert combo.itemData(idx, Qt.ToolTipRole) == combo.itemData(idx)
    finally:
        for page in pages:
            page.close()
        app.processEvents()
