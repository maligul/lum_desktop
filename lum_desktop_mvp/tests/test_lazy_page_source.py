import pytest
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.desktop.main_window import MainWindow


def test_only_first_screen_created_at_startup(tmp_path):
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'shared')
    layout = RootLayout(config.common_root)
    layout.ensure()
    window = MainWindow(config, layout)
    assert 'data_management' in window._page_instances
    assert 'monthly_page' not in window._page_instances
    window.navigation.setCurrentRow(2)
    app.processEvents()
    assert 'monthly_page' in window._page_instances
    window.close()


def test_visiting_loaded_page_refreshes_invalidated_shared_manifest_cache(tmp_path, wait_for_qt):
    import json
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / 'shared')
    layout = RootLayout(config.common_root)
    layout.ensure()
    window = MainWindow(config, layout)
    window.navigation.setCurrentRow(2)
    page = window.monthly_page
    assert page.period_combo.count() == 0
    record = {'run_id': 'r-test', 'group': 'monthly_summary', 'period': '2026-09',
              'status': 'success', 'extracted_at': '2026-10-01T12:00:00+03:00',
              'started_at': '2026-10-01T12:00:00+03:00', 'datasets': {}}
    layout.run_manifests.mkdir(parents=True, exist_ok=True)
    layout.run_manifest_path('r-test').write_text(json.dumps(record), encoding='utf-8')
    page.catalog.invalidate_cache()
    window.navigation.setCurrentRow(0)
    window.navigation.setCurrentRow(2)
    # v0.1.35: the refresh runs off the GUI thread; the visible empty page
    # is filled as soon as the background snapshot arrives.
    wait_for_qt(lambda: page.period_combo.currentData() == '2026-09')
    window.close()
