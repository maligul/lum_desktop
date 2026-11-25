from pathlib import Path
from time import perf_counter

from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.screens.base import ExplorerPage
from lum_app.desktop.main_window import MainWindow
from lum_app.paths import RootLayout
from lum_app.storage.query import ColumnInfo, PageResult


class DummyExplorerPage(ExplorerPage):
    def build_source_sql(self) -> str:
        return "SELECT 1 AS id"


def test_result_always_releases_busy_state_without_expensive_auto_resize(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    page = DummyExplorerPage(config, RootLayout(config.common_root), "Test", "Test")
    page.schema_ready = True
    page.show()
    app.processEvents()

    columns = tuple(ColumnInfo(f"column_{index}", "VARCHAR") for index in range(150))
    rows = tuple(
        tuple(f"value-{row}-{column}" for column in range(150))
        for row in range(200)
    )
    result = PageResult(
        columns=columns,
        rows=rows,
        total_rows=200,
        limit=500,
        offset=0,
        has_more=False,
    )

    page._set_busy(True, "Test")
    assert page.busy is True
    assert page.query_button.isEnabled() is False

    started = perf_counter()
    page._query_succeeded((page.source_generation, "SELECT 1", result, 0.05))
    elapsed = perf_counter() - started

    assert elapsed < 2
    assert page.busy is False
    assert page.query_button.isEnabled() is True
    assert page.export_button.isEnabled() is True
    assert page.progress.isHidden() is True
    page.close()


def test_page_limit_selector_resets_pagination(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    page = DummyExplorerPage(config, RootLayout(config.common_root), "Test", "Test")
    page.schema_ready = True
    page.offset = 500

    page.page_limit_combo.setCurrentIndex(page.page_limit_combo.findData(250))
    app.processEvents()

    assert page._page_limit() == 250
    assert page.offset == 0
    assert "250" in page.page_label.text()
    page.close()


def test_hourly_jobs_and_results_are_separate_and_meter_titles_match(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    layout = RootLayout(config.common_root)
    layout.ensure()
    window = MainWindow(config, layout)

    jobs = [window.data_management.job_combo.itemData(index)
            for index in range(window.data_management.job_combo.count())]
    assert "hourly_both" not in jobs
    assert "hourly_production" in jobs
    assert "hourly_consumption" in jobs
    assert window.hourly_production_page.dataset_combo.count() == 1
    assert window.hourly_production_page.dataset_combo.currentData() == "production"
    assert window.hourly_consumption_page.dataset_combo.count() == 1
    assert window.hourly_consumption_page.dataset_combo.currentData() == "consumption"
    navigation = [window.navigation.item(index).text()
                  for index in range(window.navigation.count())]
    assert "4- Saatlik Üretim" in navigation
    assert "4- Saatlik Tüketim" in navigation
    assert "5- Onaylı Sayaç Verileri- Saatlik" in navigation
    assert "6- Tek/Üç Zamanlı Sayaç Detay" in navigation
    window.close()
