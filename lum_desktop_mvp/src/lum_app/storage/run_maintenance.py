"""Close runs stuck in ``running`` after a crash (v0.1.37).

A manifest that says ``running`` blocks Trash ("aktif cekim silinemez") and
can never finish by itself once its process is gone. Such a run may be
closed as ``failed`` only when *all* of these hold:

* the manifest is still ``running`` and older than ``min_age_hours``;
* no file in the run's data folder changed within ``min_age_hours``;
* every writer lock of its group/period can actually be acquired now
  (no active ETL on any machine), under the shared Trash guard.

Only the manifest's status is changed; an ``abandoned`` record documents
who/when/why. Data files are never touched. The run then goes through the
normal Trash checks like any other failed run.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import getpass
import os
from pathlib import Path
import socket
import stat
import time
from typing import Any

from lum_app.atomic import FileLock, atomic_write_json
from lum_app.errors import DatasetLockedError
from lum_app.lock_guard import guard_file
from lum_app.paths import RootLayout
from lum_app.storage.run_use import _guard
from lum_app.storage.trash_inventory import TrashSafetyError, _read_manifest, valid_run_id

DEFAULT_MIN_AGE_HOURS = 24.0


class RunMaintenanceError(ValueError):
    """The run cannot be closed safely (active, too recent or not running)."""


@dataclass(frozen=True)
class AbandonedRun:
    run_id: str
    group: str
    period: str
    age_hours: float
    file_count: int
    total_bytes: int


def writer_lock_paths(layout: RootLayout, group: str, period: str) -> list[Path]:
    """Every lock an ETL writer of this group/period may hold."""
    names = {f'{group}_{period}.lock'}
    if group.startswith('approved_meter'):
        names.add(f'approved_meter_{period}.lock')
    return [layout.locks / name for name in sorted(names)]


def _newest_activity(run_dir: Path) -> tuple[float, int, int]:
    """(newest mtime, file count, bytes) of a run folder; links never followed."""
    newest, files, size = 0.0, 0, 0
    if not run_dir.is_dir():
        return newest, files, size
    pending = [run_dir]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                newest = max(newest, info.st_mtime)
                if stat.S_ISDIR(info.st_mode) and not entry.is_symlink():
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(info.st_mode):
                    files += 1
                    size += info.st_size
    return newest, files, size


def _assess(layout: RootLayout, path: Path, min_age_hours: float,
            now: float) -> tuple[AbandonedRun | None, str]:
    try:
        doc = _read_manifest(path, expected_run_id=path.stem)
    except TrashSafetyError as exc:
        return None, f'manifest guvenilir degil: {exc}'
    if doc.get('status') != 'running':
        return None, 'durum running degil'
    group, period, run_id = doc['group'], doc['period'], doc['run_id']
    manifest_age = (now - path.stat().st_mtime) / 3600
    newest, files, size = _newest_activity(layout.run_data_dir(group, period, run_id))
    activity_age = (now - max(newest, path.stat().st_mtime)) / 3600
    if manifest_age < min_age_hours or activity_age < min_age_hours:
        return None, f'son {min_age_hours:.0f} saatte degisiklik var'
    if any(lock.exists() for lock in writer_lock_paths(layout, group, period)):
        return None, 'ayni grup/donem icin kilit dosyasi var (aktif cekim olabilir)'
    return AbandonedRun(run_id, group, period, round(activity_age, 1), files, size), ''


def find_abandoned_runs(layout: RootLayout, *,
                        min_age_hours: float = DEFAULT_MIN_AGE_HOURS) -> list[AbandonedRun]:
    """Read-only: candidates that mark_abandoned() would accept right now."""
    folder = layout.run_manifests
    if not folder.is_dir():
        return []
    now = time.time()
    found = []
    for path in sorted(folder.glob('*.json')):
        candidate, _reason = _assess(layout, path, min_age_hours, now)
        if candidate is not None:
            found.append(candidate)
    return found


def mark_abandoned(layout: RootLayout, run_id: str, *,
                   min_age_hours: float = DEFAULT_MIN_AGE_HOURS) -> dict[str, Any]:
    """Close one stuck run as ``failed``; every check repeated under the locks."""
    run_id = valid_run_id(run_id)
    path = layout.run_manifest_path(run_id)
    if not path.is_file():
        raise RunMaintenanceError(f'Cekim bulunamadi: {run_id}')
    header = _read_manifest(path, expected_run_id=run_id)
    with guard_file(_guard(layout)), ExitStack() as stack:
        for lock in writer_lock_paths(layout, header['group'], header['period']):
            try:
                stack.enter_context(FileLock(lock, timedelta(hours=48)))
            except DatasetLockedError as exc:
                raise RunMaintenanceError(
                    f"Ayni donem/grup icin bir cekim halen calisiyor olabilir: "
                    f"{header['group']}/{header['period']}"
                ) from exc
        # Re-assess while holding the guard and writer locks (time-of-check).
        candidate, reason = _assess_locked(layout, path, min_age_hours)
        if candidate is None:
            raise RunMaintenanceError(f'{run_id} kapatilamaz: {reason}')
        doc = _read_manifest(path, expected_run_id=run_id)
        doc['status'] = 'failed'
        doc['abandoned'] = {
            'at': datetime.now(UTC).isoformat(timespec='seconds'),
            'by': getpass.getuser(), 'host': socket.gethostname(),
            'previous_status': 'running',
            'reason': (f'{candidate.age_hours} saattir degisiklik yok; aktif yazici kilidi '
                       'alinabildi. Uygulama/oturum cekim sirasinda kapanmis olabilir.'),
        }
        atomic_write_json(path, doc)
        return {'run_id': run_id, 'group': candidate.group, 'period': candidate.period,
                'age_hours': candidate.age_hours, 'file_count': candidate.file_count}


def _assess_locked(layout: RootLayout, path: Path,
                   min_age_hours: float) -> tuple[AbandonedRun | None, str]:
    """Like _assess, but our own freshly created lock files are expected."""
    try:
        doc = _read_manifest(path, expected_run_id=path.stem)
    except TrashSafetyError as exc:
        return None, f'manifest guvenilir degil: {exc}'
    if doc.get('status') != 'running':
        return None, 'durum running degil'
    now = time.time()
    group, period, run_id = doc['group'], doc['period'], doc['run_id']
    newest, files, size = _newest_activity(layout.run_data_dir(group, period, run_id))
    manifest_age = (now - path.stat().st_mtime) / 3600
    activity_age = (now - max(newest, path.stat().st_mtime)) / 3600
    if manifest_age < min_age_hours or activity_age < min_age_hours:
        return None, f'son {min_age_hours:.0f} saatte degisiklik var'
    return AbandonedRun(run_id, group, period, round(activity_age, 1), files, size), ''
