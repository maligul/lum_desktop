"""Qt integration: screen 2's displayed and exported source must match screen 3's normalized data."""
from __future__ import annotations

import json

import pytest

pytest.importorskip('duckdb')
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.screens.approved_meter import ApprovedMeterPage
from lum_app.paths import RootLayout


def test_screen2_defaults_to_normalized_but_keeps_raw_as_explicit_option(tmp_path, wait_for_qt):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'common')
    layout = RootLayout(config.common_root)
    layout.ensure()
    period = '2026-08'
    run_id = 'r-test-normalized-view'
    datasets = {}
    for name, rows in (('approved_meter', 3), ('approved_meter_normalized', 1)):
        rel = f'data/approved_meter/period={period}/run_id={run_id}/{name}/part-000.parquet'
        path = layout.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        datasets[name] = {'rows': rows, 'files': [rel]}
    layout.run_manifest_path(run_id).write_text(json.dumps({
        'run_id': run_id, 'group': 'approved_meter', 'period': period,
        'status': 'success', 'extracted_at': '2026-10-12T08:22:00+03:00',
        'started_at': '2026-10-12T08:22:00+03:00', 'datasets': datasets,
    }), encoding='utf-8')

    page = ApprovedMeterPage(config, layout)
    try:
        wait_for_qt(lambda: not page._catalog_loading)
        page.schema_timer.stop()
        assert page.dataset_combo.currentData() == 'approved_meter_normalized'
        assert page.dataset_combo.itemText(0).startswith('Normalize')
        assert 'approved_meter_normalized' in page.build_source_sql()
        assert 'Excel' in page.description_label.text()

        raw_idx = page.dataset_combo.findData('approved_meter')
        page._remember_user_view(raw_idx)
        page.dataset_combo.setCurrentIndex(raw_idx)
        assert page.dataset_combo.currentData() == 'approved_meter'
        assert 'approved_meter/part-000.parquet' in page.build_source_sql().replace('\\', '/')
        assert 'ham kayıtları dışa aktarır' in page.description_label.text().lower()

        page.reload()
        wait_for_qt(lambda: not page._catalog_loading)
        page.schema_timer.stop()
        assert page.dataset_combo.currentData() == 'approved_meter'
    finally:
        page.schema_timer.stop()
        page.thread_pool.waitForDone(5000)
        page.close()
        app.processEvents()
