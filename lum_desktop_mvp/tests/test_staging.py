from pathlib import Path

import pytest

import lum_app.etl.run_store as module
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout


def test_staging_publish_and_cleanup(tmp_path: Path):
    layout = RootLayout(tmp_path / "common")
    layout.ensure()
    store = RunStore(layout, "hourly_detail", "2026-08")
    staging = tmp_path / "local"
    store.commit_batch({"production": [{"value": 42}]}, [], staging_dir=staging)
    assert store.manifest["datasets"]["production"]["rows"] == 1
    assert list(staging.iterdir()) == []


def test_failed_transfer_retains_local_file_without_publishing(tmp_path: Path, monkeypatch):
    layout = RootLayout(tmp_path / "common")
    layout.ensure()
    store = RunStore(layout, "hourly_detail", "2026-08")
    staging = tmp_path / "local"

    def fail(*args):
        raise OSError("network unavailable")

    monkeypatch.setattr(module, "copy_file_atomic", fail)
    with pytest.raises(OSError, match="network unavailable"):
        store.commit_batch({"production": [{"value": 42}]}, [], staging_dir=staging)
    assert not store.manifest["datasets"]
    assert not list(store.batch_dir.glob("*.json"))
    assert len(list(staging.glob("*/production.parquet"))) == 1
    assert len(list(staging.glob("*/recovery.json"))) == 1
