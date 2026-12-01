"""v0.1.37 P3: Trash ownership checks list each directory once.

Measured on the shared root (26.11): 9 401 files x 16 metadata calls =
151 516 calls, 470 s for a 1-file run. Guarantees must not weaken.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from lum_app.paths import RootLayout
from lum_app.storage import trash_inventory as inv
from lum_app.storage.trash import TrashService
from lum_app.storage.trash_inventory import TrashSafetyError, build_deletion_inventory


def _symlink(link: Path, target: Path, *, directory=False):
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows symlink requires privilege')
        raise


def add_run(layout, run_id, *, files=1, depth_batches=True, group='monthly_summary', period='2026-09'):
    base = layout.run_data_dir(group, period, run_id)
    listed = []
    for i in range(files):
        folder = base / 'production' / f'batch={i:04d}' if depth_batches else base
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'part-{i:04d}.parquet'
        path.write_bytes(b'PAR1')
        listed.append(path.relative_to(layout.root).as_posix())
    manifest = {'run_id': run_id, 'group': group, 'period': period, 'status': 'success',
                'datasets': {'production': {'files': listed}}}
    layout.run_manifest_path(run_id).parent.mkdir(parents=True, exist_ok=True)
    layout.run_manifest_path(run_id).write_text(json.dumps(manifest), encoding='utf-8')
    return base, manifest


class Calls:
    def __init__(self, monkeypatch):
        self.meta = 0
        self.listings = 0
        for name in ('is_symlink', 'is_junction', 'resolve'):
            original = getattr(Path, name, None)
            if original is None:
                continue

            def counting(path, *a, _original=original, **k):
                self.meta += 1
                return _original(path, *a, **k)
            monkeypatch.setattr(Path, name, counting)
        original_scandir = os.scandir

        def scandir(*a, **k):
            self.listings += 1
            return original_scandir(*a, **k)
        monkeypatch.setattr(inv.os, 'scandir', scandir)


def _count(layout, monkeypatch):
    with monkeypatch.context() as patch:
        calls = Calls(patch)
        build_deletion_inventory(layout, 'r-target')
    return calls


@pytest.mark.parametrize('runs', [6, 12])
def test_metadata_calls_do_not_grow_with_files_per_run(tmp_path, monkeypatch, runs):
    small = RootLayout(tmp_path / 'small')
    large = RootLayout(tmp_path / 'large')
    for layout, files in ((small, 10), (large, 30)):
        add_run(layout, 'r-target')
        for n in range(runs):
            add_run(layout, f'r-other-{n:02d}', files=files)
    few, many = _count(small, monkeypatch), _count(large, monkeypatch)
    # Old method: ~16 per-path metadata calls per file (2 063 for 12x10 files).
    assert few.meta == many.meta, (few.meta, many.meta)
    assert many.meta <= 4 * runs + 40
    # Listings grow with directories (one per batch directory), never per path component.
    dirs_large = sum(1 for d in large.root.rglob('*') if d.is_dir())
    assert many.listings <= dirs_large + 5


def test_hidden_link_anywhere_in_other_run_tree_is_rejected(tmp_path):
    layout = RootLayout(tmp_path)
    target, _ = add_run(layout, 'r-target', files=2)
    other, _ = add_run(layout, 'r-other', files=2)
    # Not listed in any manifest: the old per-path check could not see it.
    _symlink(other / 'production' / 'extra', target / 'production', directory=True)
    with pytest.raises(TrashSafetyError, match='r-other'):
        build_deletion_inventory(layout, 'r-target')


def test_link_in_shared_ancestor_of_other_run_is_rejected(tmp_path):
    layout = RootLayout(tmp_path)
    add_run(layout, 'r-target', period='2026-09')
    real = tmp_path / 'elsewhere'
    real.mkdir()
    period_link = layout.root / 'data' / 'monthly_summary' / 'period=2026-10'
    _symlink(period_link, real, directory=True)
    add_run(layout, 'r-other', period='2026-10')
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-target')


def test_shared_physical_reference_still_detected_without_links(tmp_path):
    layout = RootLayout(tmp_path)
    target, manifest = add_run(layout, 'r-target', files=2)
    add_run(layout, 'r-other', files=1)
    doc = json.loads(layout.run_manifest_path('r-other').read_text(encoding='utf-8'))
    doc['datasets']['production']['files'].append(manifest['datasets']['production']['files'][0])
    layout.run_manifest_path('r-other').write_text(json.dumps(doc), encoding='utf-8')
    result = build_deletion_inventory(layout, 'r-target')
    assert result.shared_references == ('r-other',)


def test_own_manifest_file_missing_or_outside_run_rejected(tmp_path):
    layout = RootLayout(tmp_path)
    _, manifest = add_run(layout, 'r-target', files=2)
    add_run(layout, 'r-other')
    for bad in ('data/monthly_summary/period=2026-09/run_id=r-target/production/missing.parquet',
                manifest['datasets']['production']['files'][0].replace('r-target', 'r-other')):
        doc = dict(manifest)
        doc['datasets'] = {'production': {'files': [bad]}}
        layout.run_manifest_path('r-target').write_text(json.dumps(doc), encoding='utf-8')
        with pytest.raises(TrashSafetyError):
            build_deletion_inventory(layout, 'r-target')


def test_purge_reference_check_uses_same_scan(tmp_path, monkeypatch):
    layout = RootLayout(tmp_path)
    add_run(layout, 'r-target')
    for n in range(8):
        add_run(layout, f'r-other-{n}', files=10)
    service = TrashService(layout)
    doc = {'group': 'monthly_summary', 'period': '2026-09', 'run_id': 'r-target'}
    calls = Calls(monkeypatch)
    service._check_retained_references(doc, for_purge=True)
    assert calls.meta <= 4 * 8 + 40, calls.meta
