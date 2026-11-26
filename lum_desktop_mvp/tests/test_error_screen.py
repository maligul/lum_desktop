from pathlib import Path

from PySide6.QtWidgets import QApplication

from lum_app.config import AppConfig
from lum_app.desktop.screens.errors import ErrorLogPage
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout


def test_error_page_reads_partial_run_errors(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    layout = RootLayout(config.common_root)
    layout.ensure()

    store = RunStore(layout, "approved_meter", "2026-08")
    store.commit_batch(
        {
            "errors": [
                {
                    "_lum_source_id": "201",
                    "request_name": "approved_meter",
                    "mrc_id": 7,
                    "meter_ids": [201],
                    "error": "test error",
                }
            ]
        },
        [
            {
                "dataset": "approved_meter",
                "source_id": "201",
                "status": "error",
                "error": "test error",
            }
        ],
        batch_name="errors",
    )
    manifest = store.finish()
    assert manifest["status"] == "partial"

    from conftest import warm_gui_catalog
    warm_gui_catalog(layout)
    page = ErrorLogPage(config, layout)
    page.group_combo.setCurrentIndex(page.group_combo.findData("approved_meter"))
    app.processEvents()

    assert page.run_combo.count() == 1
    source = page.build_source_sql()
    result = page.engine.page(source, limit=100)
    assert len(result.rows) == 1
    assert "error" in {column.name for column in result.columns}
    page.close()


def test_hourly_performance_defaults() -> None:
    config = AppConfig()
    assert config.etl.hourly_max_workers == 15
    assert config.etl.hourly_pending_factor == 10
    assert config.etl.hourly_write_queue_size == 2
    assert config.etl.hourly_checkpoint_every == 250
