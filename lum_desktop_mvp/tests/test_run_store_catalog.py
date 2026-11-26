from pathlib import Path

from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog


def test_run_store_and_catalog(tmp_path: Path) -> None:
    layout = RootLayout(tmp_path / "common")
    layout.ensure()
    store = RunStore(layout, "monthly_summary", "2026-08")
    store.commit_batch(
        {"production": [{"_lum_source_id": "A", "meterId": 201, "production": 200.0}]},
        [
            {
                "dataset": "production",
                "source_id": "A",
                "status": "success",
                "row_count": 1,
            }
        ],
        batch_name="batch-1",
    )
    manifest = store.finish()
    assert manifest["status"] == "success"

    catalog = RunCatalog(layout)
    run = catalog.latest("monthly_summary", "2026-08")
    assert run.run_id == store.run_id
    assert catalog.files(run, "production")[0].is_file()
    assert {item["name"] for item in run.datasets["production"]["columns"]} >= {
        "meterId",
        "production",
        "_lum_extracted_at",
    }
    assert catalog.resolve_columns([run], ("production",)) is not None
    assert (store.run_dir / "_completed_sources.json").is_file()
    for batch_manifest in store.batch_dir.glob("*.json"):
        batch_manifest.unlink()
    # B1 (v0.1.29): only verified batch files prove completion; a stale
    # _completed_sources index alone must not skip a source on resume.
    assert catalog.completed_source_ids("monthly_summary", "2026-08", "production") == set()


def test_successful_retry_supersedes_previous_error(tmp_path: Path) -> None:
    layout = RootLayout(tmp_path / "common")
    layout.ensure()
    store = RunStore(layout, "hourly_detail", "2026-08")
    store.commit_batch(
        {"errors": [{"_lum_source_id": "55", "error": "temporary"}]},
        [{"dataset": "production", "source_id": "55", "status": "error"}],
        batch_name="attempt-1",
    )
    store.commit_batch(
        {"production": [{"_lum_source_id": "55", "hour": 1, "value": 3}]},
        [{"dataset": "production", "source_id": "55", "status": "success"}],
        batch_name="attempt-2",
    )
    manifest = store.finish()
    assert manifest["status"] == "success"
    assert manifest["error_count"] == 0


def test_commit_batch_does_not_rescan_previous_batches(tmp_path: Path) -> None:
    layout = RootLayout(tmp_path / "common")
    layout.ensure()
    store = RunStore(layout, "monthly_summary", "2026-08")
    store.commit_batch(
        {"production": [{"_lum_source_id": "1", "value": 1}]},
        [{"dataset": "production", "source_id": "1", "status": "success"}],
        batch_name="batch-1",
    )

    def unexpected_rescan():
        raise AssertionError("commit_batch eski batch manifestlerini yeniden taramamalı")

    store._batch_manifests = unexpected_rescan  # type: ignore[method-assign]
    store.commit_batch(
        {"production": [{"_lum_source_id": "2", "value": 2}]},
        [{"dataset": "production", "source_id": "2", "status": "success"}],
        batch_name="batch-2",
    )
    assert store.finish()["datasets"]["production"]["rows"] == 2


def test_incremental_error_count_handles_repeated_source_and_resume(tmp_path: Path) -> None:
    layout = RootLayout(tmp_path / "common")
    layout.ensure()
    store = RunStore(layout, "hourly_detail", "2026-08")
    store.commit_batch({}, [
        {"dataset": "production", "source_id": "1", "status": "error"},
        {"dataset": "production", "source_id": "2", "status": "error"},
    ], batch_name="first")
    assert store.manifest["error_count"] == 2
    store.commit_batch({}, [
        {"dataset": "production", "source_id": "1", "status": "success"},
        {"dataset": "production", "source_id": "2", "status": "error"},
    ], batch_name="second")
    assert store.manifest["error_count"] == 1

    resumed = RunStore(layout, "hourly_detail", "2026-08", run_id=store.run_id)
    resumed.commit_batch({}, [
        {"dataset": "production", "source_id": "2", "status": "success"},
    ], batch_name="third")
    assert resumed.finish()["error_count"] == 0
