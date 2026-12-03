"""P4/T1 guarantee: a held writer lock refuses the run before any login or HTTP."""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from lum_app.atomic import FileLock
from lum_app.config import AppConfig
from lum_app.errors import DatasetLockedError
from lum_app.etl.monthly import MonthlySummaryPipeline
from lum_app.paths import RootLayout


class NoNetworkClient:
    def __getattr__(self, name):
        pytest.fail(f'network/login touched while locked: {name}')


def test_locked_period_refuses_before_any_request(tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    config = AppConfig()
    services = replace(config.services, all_tax_no_url='https://x/a', monthly_production_url='https://x/b',
                       monthly_consumption_url='https://x/c', monthly_irregularity_url='https://x/d')
    config = replace(config, services=services, auth=replace(config.auth, cas_url='https://x/cas'))
    with FileLock(layout.locks / 'monthly_summary_2026-10.lock', timedelta(hours=12)):
        with pytest.raises(DatasetLockedError):
            MonthlySummaryPipeline(config, layout, NoNetworkClient()).run('2026-10')
    assert not list(layout.run_manifests.glob('*.json'))      # no run was created
