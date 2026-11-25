import json
from pathlib import Path

import pytest

from lum_app.paths import RootLayout
from lum_app.storage.trash_inventory import build_deletion_inventory, TrashSafetyError


def add_run(layout, run_id, *, group='monthly_summary', period='2026-09', files=True):
    base = layout.run_data_dir(group, period, run_id)
    base.mkdir(parents=True, exist_ok=True)
    filename = base / 'part-0000.parquet'
    if files:
        filename.write_bytes(b'PAR1-test-data')
    manifest = {
        'run_id': run_id, 'group': group, 'period': period, 'status': 'success',
        'datasets': {'production': {'files': [filename.relative_to(layout.root).as_posix()] if files else []}},
    }
    layout.run_manifest_path(run_id).parent.mkdir(parents=True, exist_ok=True)
    layout.run_manifest_path(run_id).write_text(json.dumps(manifest), encoding='utf-8')
    return base, filename, manifest


def test_inventory_counts_owned_files_and_bytes(tmp_path):
    layout = RootLayout(tmp_path)
    _, path, _ = add_run(layout, 'r-one')
    result = build_deletion_inventory(layout, 'r-one')
    assert result.file_count == 1
    assert result.total_bytes == len(b'PAR1-test-data')
    assert result.manifest_path == layout.run_manifest_path('r-one')
    assert result.shared_references == ()


@pytest.mark.parametrize('bad', ['../outside.parquet', '/etc/passwd', r'C:\Windows\bad.parquet'])
def test_absolute_or_parent_path_rejected(tmp_path, bad):
    layout = RootLayout(tmp_path)
    _, _, manifest = add_run(layout, 'r-one')
    manifest['datasets']['production']['files'] = [bad]
    layout.run_manifest_path('r-one').write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-one')


def test_symlink_or_junction_outside_root_rejected(tmp_path):
    layout = RootLayout(tmp_path)
    base, _, manifest = add_run(layout, 'r-one')
    external = tmp_path / 'outside.parquet'
    external.write_bytes(b'outside')
    shortcut = base / 'link.parquet'
    try:
        shortcut.symlink_to(external)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows symlink requires privilege')
        raise
    manifest['datasets']['production']['files'].append(shortcut.relative_to(layout.root).as_posix())
    layout.run_manifest_path('r-one').write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-one')


def test_other_run_referencing_same_file_blocks_trash(tmp_path):
    layout = RootLayout(tmp_path)
    _, path, _ = add_run(layout, 'r-one')
    _, _, other = add_run(layout, 'r-two', files=False)
    other['datasets']['production']['files'] = [path.relative_to(layout.root).as_posix()]
    layout.run_manifest_path('r-two').write_text(json.dumps(other), encoding='utf-8')
    result = build_deletion_inventory(layout, 'r-one')
    assert result.shared_references == ('r-two',)


def test_unknown_run_or_malformed_manifest_rejected(tmp_path):
    layout = RootLayout(tmp_path)
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, '../unsafe')
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-missing')
    add_run(layout, 'r-one')
    layout.run_manifest_path('r-one').write_text('{broken')
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-one')


def test_invalid_unrelated_manifest_blocks_unverified_shared_references(tmp_path):
    layout = RootLayout(tmp_path)
    add_run(layout, 'r-one')
    layout.run_manifest_path('r-other').write_text('{broken')
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-one')


def test_other_run_symlink_to_owned_file_is_not_ignored(tmp_path):
    layout = RootLayout(tmp_path)
    _, owned, _ = add_run(layout, 'r-owned')
    directory, _, other = add_run(layout, 'r-other', files=False)
    link = directory / 'alias.parquet'
    try:
        link.symlink_to(owned)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows symlinks unavailable')
        raise
    other['datasets']['production']['files'] = [link.relative_to(layout.root).as_posix()]
    layout.run_manifest_path('r-other').write_text(json.dumps(other))
    with pytest.raises(TrashSafetyError):
        build_deletion_inventory(layout, 'r-owned')
