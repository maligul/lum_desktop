"""v0.1.37: runs stuck in 'running' can be closed safely as abandoned."""
from __future__ import annotations

from datetime import timedelta
import json
import os
import time

import pytest

from lum_app.atomic import FileLock
from lum_app.paths import RootLayout
from lum_app.storage.run_maintenance import (
    RunMaintenanceError, find_abandoned_runs, mark_abandoned,
)
from lum_app.storage.trash import TrashService

OLD = time.time() - 72 * 3600


def add_running(layout, run_id, *, group='hourly_detail', period='2026-08', age=OLD, file_age=OLD,
                status='running'):
    base = layout.run_data_dir(group, period, run_id)
    (base / 'production').mkdir(parents=True)
    part = base / 'production' / 'part-0.parquet'
    part.write_bytes(b'PAR1')
    # A real crashed run is old everywhere: files *and* folders.
    for item in (part, part.parent, base):
        os.utime(item, (file_age, file_age))
    manifest = layout.run_manifest_path(run_id)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'run_id': run_id, 'group': group, 'period': period, 'status': status,
        'started_at': '2026-09-21T15:49:26+00:00', 'parameters': {'pipeline': group},
        'datasets': {'production': {'files': [part.relative_to(layout.root).as_posix()], 'rows': 7}},
    }), encoding='utf-8')
    os.utime(manifest, (age, age))
    return manifest, part


@pytest.fixture
def layout(tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    layout.ensure()
    return layout


def test_finds_only_old_inactive_running_runs(layout):
    add_running(layout, 'r-zombie')
    add_running(layout, 'r-young', age=time.time() - 3600)
    add_running(layout, 'r-active-files', file_age=time.time() - 600)
    add_running(layout, 'r-done', status='success')
    add_running(layout, 'r-locked', period='2026-07')
    (layout.locks / 'hourly_detail_2026-07.lock').write_text('{}', encoding='utf-8')
    found = {item.run_id: item for item in find_abandoned_runs(layout)}
    assert set(found) == {'r-zombie'}
    assert found['r-zombie'].file_count == 1 and found['r-zombie'].age_hours >= 70


def test_approved_meter_groups_respect_pipeline_lock(layout):
    add_running(layout, 'r-meter', group='approved_meter', period='2026-07')
    (layout.locks / 'approved_meter_2026-07.lock').write_text('{}', encoding='utf-8')
    assert find_abandoned_runs(layout) == []


def test_mark_abandoned_closes_run_without_touching_data(layout):
    manifest, part = add_running(layout, 'r-zombie')
    before = json.loads(manifest.read_text(encoding='utf-8'))
    result = mark_abandoned(layout, 'r-zombie')
    after = json.loads(manifest.read_text(encoding='utf-8'))
    assert after['status'] == 'failed'
    assert after['abandoned']['previous_status'] == 'running'
    assert after['abandoned']['by'] and after['abandoned']['at']
    assert {k: v for k, v in after.items() if k not in {'status', 'abandoned'}} == \
        {k: v for k, v in before.items() if k != 'status'}
    assert part.read_bytes() == b'PAR1'
    assert result['run_id'] == 'r-zombie'
    assert not (layout.locks / 'hourly_detail_2026-08.lock').exists()   # released (.guard is permanent)
    # The run can now go to Trash through the normal safety checks.
    TrashService(layout).move_to_trash('r-zombie')


def test_mark_refuses_active_writer_young_or_non_running(layout):
    add_running(layout, 'r-zombie')
    with FileLock(layout.locks / 'hourly_detail_2026-08.lock', timedelta(hours=12)):
        with pytest.raises(RunMaintenanceError, match='calisiyor'):
            mark_abandoned(layout, 'r-zombie')
    add_running(layout, 'r-young', period='2026-06', age=time.time() - 3600)
    with pytest.raises(RunMaintenanceError):
        mark_abandoned(layout, 'r-young')
    add_running(layout, 'r-done', period='2026-05', status='success')
    with pytest.raises(RunMaintenanceError):
        mark_abandoned(layout, 'r-done')
    add_running(layout, 'r-busy', period='2026-04', file_age=time.time() - 60)
    with pytest.raises(RunMaintenanceError):
        mark_abandoned(layout, 'r-busy')
