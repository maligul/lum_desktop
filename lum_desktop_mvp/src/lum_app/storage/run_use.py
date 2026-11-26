"""Shared-root, cross-process read leases for query/export/diagnostic operations."""
from __future__ import annotations

import os
import socket
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Iterator

from lum_app.atomic import FileLock, atomic_write_json, read_json
from lum_app.errors import DatasetNotFoundError
from lum_app.lock_guard import guard_file
from lum_app.paths import RootLayout
from lum_app.storage.trash_inventory import TrashSafetyError, valid_run_id


def _guard(layout: RootLayout) -> Path:
    return layout.locks / 'trash-mutation.guard'


def _lease_is_live(path: Path) -> bool:
    """Unknown and remote ownership is always live; reclaim proven dead local PID."""
    try:
        if path.is_symlink() or not path.is_file():
            return True
        payload = read_json(path)
        host, pid, token = payload['host'], payload['pid'], payload['token']
        if not isinstance(host, str) or not isinstance(pid, int) or not isinstance(token, str):
            return True
        if not host or not token or pid <= 0:
            return True
        if host.casefold() != socket.gethostname().casefold():
            return True
        if FileLock._local_process_alive(pid):
            return True
        path.unlink()
        return False
    except (OSError, KeyError, ValueError, TypeError):
        return True


def _has_live_under_guard(layout: RootLayout, run_id: str) -> bool:
    folder = layout.run_leases / valid_run_id(run_id)
    if not folder.exists():
        return False
    if folder.is_symlink() or not folder.is_dir():
        return True
    try:
        return any(_lease_is_live(file) for file in folder.iterdir())
    except OSError:
        return True


def has_live_read_leases(layout: RootLayout, run_id: str) -> bool:
    with guard_file(_guard(layout)):
        return _has_live_under_guard(layout, run_id)


@contextmanager
def run_read_lease(layout: RootLayout, run_ids: tuple[str, ...]) -> Iterator[None]:
    """Admit a reader only before Trash tombstone, retain lease through I/O.

    Acquisition and tombstone placement both hold the same cross-process
    OS guard, preventing a reader/delete check-then-act race.
    """
    ids = tuple(sorted({valid_run_id(run_id) for run_id in run_ids}))
    # Readers must never create the shared root: guard_file()/mkdir would
    # otherwise build an empty LUM tree at a mistyped or offline UNC path.
    if not layout.run_manifests.is_dir():
        raise DatasetNotFoundError('Ortak LUM koku veya manifest klasoru bulunamadi; config kontrol edilmeli')
    owner = uuid.uuid4().hex
    markers: list[Path] = []
    try:
        with guard_file(_guard(layout)):
            for run_id in ids:
                tombstone = layout.trash / '_tombstones' / f'{run_id}.json'
                if tombstone.exists() or not layout.run_manifest_path(run_id).is_file():
                    raise TrashSafetyError(f'Cekim Cop Kutusuna tasiniyor veya bulunamiyor: {run_id}')
            for run_id in ids:
                folder = layout.run_leases / run_id
                if folder.is_symlink():
                    raise TrashSafetyError('Okuma kilidi dizini sembolik baglanti')
                folder.mkdir(parents=True, exist_ok=True)
                marker = folder / (owner + '.json')
                atomic_write_json(marker, {
                    'host': socket.gethostname(), 'pid': os.getpid(),
                    'token': owner, 'created_at': datetime.now(UTC).isoformat(),
                })
                markers.append(marker)
        yield
    finally:
        # Also cleans partial acquisitions, e.g. a permission error on run 2.
        if markers:
            with guard_file(_guard(layout)):
                for marker in markers:
                    try:
                        if read_json(marker).get('token') == owner:
                            marker.unlink(missing_ok=True)
                    except (OSError, ValueError, TypeError):
                        pass  # unknown/replaced ownership is never removed
