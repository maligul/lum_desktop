"""E0 source selection from existing manifests; does not create or mutate sources."""
import json
from pathlib import Path

import pytest

from lum_app.config import AppConfig
from lum_app.errors import ConfigurationError, DatasetNotFoundError
from lum_app.paths import RootLayout
from lum_app.storage.merge_diagnostics import resolve_merge_sources


def _symlink_or_skip(link: Path, target: Path) -> None:
    """Keep actual traversal tests on capable hosts; skip Windows privilege denial."""
    try:
        link.symlink_to(target)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows WinError 1314: symlink creation privilege unavailable')
        raise


def _manifest(layout: RootLayout, run_id: str, group: str, period: str,
              datasets: dict, status: str = "success") -> Path:
    layout.run_manifests.mkdir(parents=True, exist_ok=True)
    path = layout.run_manifest_path(run_id)
    path.write_text(json.dumps({
        "run_id": run_id, "group": group, "period": period,
        "status": status, "started_at": "2026-10-01T00:00:00Z",
        "datasets": datasets,
    }), encoding="utf-8")
    return path


def _file(layout: RootLayout, stem: str) -> str:
    path = layout.root / 'data' / f'{stem}.parquet'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"placeholder")
    return path.relative_to(layout.root).as_posix()


def _dataset(path: str) -> dict:
    return {"files": [path], "schema_complete": True,
            "columns": [{"name": "meterId", "data_type": "VARCHAR"},
                        {"name": "_lum_period", "data_type": "VARCHAR"}]}


def _fixture(tmp_path: Path):
    layout = RootLayout(tmp_path / "shared")
    a, b, raw = [_file(layout, name) for name in ("sum", "norm", "raw")]
    sm = _manifest(layout, "r-summary", "monthly_summary", "2026-08", {"production": _dataset(a)})
    mm = _manifest(layout, "r-meter", "approved_meter", "2026-08", {
        "approved_meter_normalized": _dataset(b), "approved_meter": _dataset(raw)})
    return layout, (sm, mm), (a, b, raw)


def test_source_selection_matches_merged_page(tmp_path):
    layout, _, paths = _fixture(tmp_path)
    config = AppConfig()
    config.columns.summary_meter_id = "meterId"
    config.columns.approved_meter_id = "meterId"
    result = resolve_merge_sources(config, layout, period="2026-08", dataset="production",
                                   summary_run_id="r-summary", meter_run_id="r-meter")
    assert result.period == "2026-08"
    assert result.meter_dataset == "approved_meter_normalized"
    assert result.summary_files == (layout.root / paths[0],)
    assert result.meter_files == (layout.root / paths[1],)
    assert result.raw_meter_files == (layout.root / paths[2],)
    assert result.summary_columns[0].name == "meterId"
    assert result.meter_columns[0].name == "meterId"


def test_normalized_missing_falls_back_to_raw(tmp_path):
    layout, (sm, mm), paths = _fixture(tmp_path)
    data = json.loads(mm.read_text(encoding="utf-8"))
    del data["datasets"]["approved_meter_normalized"]
    mm.write_text(json.dumps(data), encoding="utf-8")
    result = resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                                   summary_run_id="r-summary", meter_run_id="r-meter")
    assert result.meter_dataset == "approved_meter"
    assert result.raw_meter_files is None
    assert result.meter_files == (layout.root / paths[2],)


@pytest.mark.parametrize("field,value", [("period", "2026-09"), ("dataset", "irregularity")])
def test_wrong_period_and_missing_dataset_rejected(tmp_path, field, value):
    layout, manifests, _ = _fixture(tmp_path)
    args = {"period": "2026-08", "dataset": "production"}
    args[field] = value
    with pytest.raises((ConfigurationError, DatasetNotFoundError)):
        resolve_merge_sources(AppConfig(), layout, **args,
                              summary_run_id="r-summary", meter_run_id="r-meter")
    assert all(p.exists() for p in manifests)


def test_wrong_group_rejected(tmp_path):
    layout, (_, mm), _ = _fixture(tmp_path)
    data = json.loads(mm.read_text(encoding="utf-8"))
    data["group"] = "hourly_detail"
    mm.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="grup"):
        resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                              summary_run_id="r-summary", meter_run_id="r-meter")


def test_missing_file_rejected(tmp_path):
    layout, _, paths = _fixture(tmp_path)
    (layout.root / paths[1]).unlink()
    with pytest.raises(DatasetNotFoundError):
        resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                              summary_run_id="r-summary", meter_run_id="r-meter")


def test_manifest_path_escape_and_symlink_rejected(tmp_path):
    layout, (_, mm), _ = _fixture(tmp_path)
    data = json.loads(mm.read_text(encoding="utf-8"))
    data["datasets"]["approved_meter_normalized"]["files"] = ["../outside.parquet"]
    mm.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                              summary_run_id="r-summary", meter_run_id="r-meter")
    external = tmp_path / "outside.parquet"
    external.write_bytes(b"x")
    _symlink_or_skip(layout.root / "link.parquet", external)
    data["datasets"]["approved_meter_normalized"]["files"] = ["link.parquet"]
    mm.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                              summary_run_id="r-summary", meter_run_id="r-meter")


def test_running_run_rejected_but_partial_accepted(tmp_path):
    layout, (sm, mm), _ = _fixture(tmp_path)
    data = json.loads(mm.read_text(encoding="utf-8"))
    data["status"] = "running"
    mm.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="devam"):
        resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                              summary_run_id="r-summary", meter_run_id="r-meter")
    data["status"] = "partial"
    mm.write_text(json.dumps(data), encoding="utf-8")
    result = resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                                   summary_run_id="r-summary", meter_run_id="r-meter")
    assert result.meter_run_id == "r-meter"


def test_run_id_directory_traversal_rejected(tmp_path):
    layout, _, _ = _fixture(tmp_path)
    with pytest.raises(ConfigurationError):
        resolve_merge_sources(AppConfig(), layout, period="2026-08", dataset="production",
                              summary_run_id="../not-a-run", meter_run_id="r-meter")


def test_manifest_symlink_to_outside_shared_root_rejected(tmp_path):
    layout, (sm, _), _ = _fixture(tmp_path)
    outside = tmp_path / 'external.json'
    outside.write_bytes(sm.read_bytes())
    sm.unlink()
    _symlink_or_skip(sm, outside)
    with pytest.raises(ConfigurationError, match='[Mm]anifest'):
        resolve_merge_sources(AppConfig(), layout, period='2026-08', dataset='production',
                              summary_run_id='r-summary', meter_run_id='r-meter')


def test_optional_raw_missing_does_not_block_normalized_diagnostic(tmp_path):
    layout, _, paths = _fixture(tmp_path)
    (layout.root / paths[2]).unlink()
    result = resolve_merge_sources(AppConfig(), layout, period='2026-08', dataset='production',
                                   summary_run_id='r-summary', meter_run_id='r-meter')
    assert result.meter_dataset == 'approved_meter_normalized'
    assert result.meter_files == (layout.root / paths[1],)
    assert result.raw_meter_files is None


def test_symlink_helper_skips_windows_1314_without_privilege(tmp_path, monkeypatch):
    def fail_symlink(*_args, **_kwargs):
        error = OSError(13, 'insufficient privilege')
        error.winerror = 1314
        raise error

    monkeypatch.setattr(Path, 'symlink_to', fail_symlink)
    with pytest.raises(pytest.skip.Exception, match='1314'):
        _symlink_or_skip(tmp_path / 'link.parquet', tmp_path / 'outside.parquet')


def test_symlink_helper_does_not_hide_unrelated_errors(tmp_path, monkeypatch):
    def fail_symlink(*_args, **_kwargs):
        raise OSError('simulated I/O error')

    monkeypatch.setattr(Path, 'symlink_to', fail_symlink)
    with pytest.raises(OSError, match='simulated I/O error'):
        _symlink_or_skip(tmp_path / 'link.parquet', tmp_path / 'outside.parquet')


def test_period_mismatch_gives_correct_cli_option(tmp_path):
    layout, _, _ = _fixture(tmp_path)
    with pytest.raises(ConfigurationError, match=r'--period 2026-08'):
        resolve_merge_sources(AppConfig(), layout, period='2026-09', dataset='production',
                              summary_run_id='r-summary', meter_run_id='r-meter')
