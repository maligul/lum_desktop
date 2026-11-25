import pytest
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.storage.run_use import has_live_read_leases
import lum_app.storage.merge_diagnostics as module


def test_diagnostic_keeps_both_source_runs_leased_during_execution(tmp_path, monkeypatch):
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path)
    layout = RootLayout(tmp_path)
    for name in ('r-summary', 'r-meter'):
        path = layout.run_manifest_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{}')
    monkeypatch.setattr(module, '_run_merge_diagnostic_impl',
                        lambda *a, **kw: (
                            has_live_read_leases(layout, 'r-summary'),
                            has_live_read_leases(layout, 'r-meter'),
                        ), raising=False)
    result = module.run_merge_diagnostic(config, period='2026-09', dataset='production',
                  summary_run_id='r-summary', meter_run_id='r-meter')
    assert result == (True, True)
    assert not has_live_read_leases(layout, 'r-summary')
    assert not has_live_read_leases(layout, 'r-meter')
