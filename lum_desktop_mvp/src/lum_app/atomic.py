from __future__ import annotations

import json
import os
import socket
import tempfile
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self
import uuid

from lum_app.lock_guard import guard_file

from lum_app.errors import DatasetLockedError


def create_sibling_temp(
    target: Path,
    *,
    prefix: str = ".tmp-",
    suffix: str = ".tmp",
) -> tuple[int, Path]:
    """Hedefin yanında, Windows MAX_PATH payını tüketmeyen kısa geçici dosya açar."""

    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=prefix,
        suffix=suffix,
        dir=target.parent,
    )
    return descriptor, Path(temp_name)


def atomic_write_json(path: Path, value: Any) -> None:
    descriptor, temp_path = create_sibling_temp(path, prefix=".js-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        result = json.load(handle)
    if not isinstance(result, dict):
        raise TypeError(f"JSON nesne olmalı: {path}")
    return result


class FileLock(AbstractContextManager["FileLock"]):
    """Cross-machine ETL lock; never reclaim by age without proven dead owner."""

    def __init__(self, path: Path, stale_after: timedelta) -> None:
        self.path = path
        self.stale_after = stale_after  # backwards-compatible parameter, not recovery rule
        self.acquired = False
        self.owner_id: str | None = None

    @staticmethod
    def _local_process_alive(pid: int) -> bool:
        if pid <= 0:
            return True  # invalid/unknown PID must never be reclaimed
        if pid == os.getpid():
            return True
        if os.name == 'nt':
            import ctypes
            query = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
            handle = ctypes.windll.kernel32.OpenProcess(query, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            error = ctypes.windll.kernel32.GetLastError()
            # 87: invalid PID; 1168: process no longer exists. All other
            # errors, notably access-denied (5), are treated as live.
            return error not in (87, 1168)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True

    def _recover_dead_local(self) -> None:
        try:
            details = read_json(self.path)
            owner_host = details['host']
            owner_pid = details['pid']
            if not isinstance(owner_host, str) or not isinstance(owner_pid, int):
                return
            if owner_host.casefold() != socket.gethostname().casefold():
                return
            if self._local_process_alive(owner_pid):
                return
        except (OSError, KeyError, TypeError, ValueError):
            return
        suffix = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
        orphan_path = self.path.with_name(f'{self.path.name}.orphaned.{suffix}.{uuid.uuid4().hex[:6]}')
        os.replace(self.path, orphan_path)

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with guard_file(self.path.with_name(self.path.name + '.guard')):
            if self.path.exists():
                self._recover_dead_local()
            self.owner_id = uuid.uuid4().hex
            try:
                descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError as exc:
                try:
                    details = read_json(self.path)
                    owner = f"{details.get('host', '?')} / PID {details.get('pid', '?')}"
                except (OSError, TypeError, ValueError):
                    owner = 'bilinmeyen surec'
                self.owner_id = None
                raise DatasetLockedError(
                    f'Bu donem/veri turu icin baska bir yenileme calisiyor: {owner}'
                ) from exc
            try:
                with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
                    json.dump({
                        'pid': os.getpid(), 'host': socket.gethostname(),
                        'created_at': datetime.now(UTC).isoformat(),
                        'owner_id': self.owner_id,
                    }, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                # Under the guard, this file still belongs to this acquisition.
                self.path.unlink(missing_ok=True)
                self.owner_id = None
                raise
            self.acquired = True
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if not self.acquired:
            return
        try:
            with guard_file(self.path.with_name(self.path.name + '.guard')):
                try:
                    current = read_json(self.path)
                except (OSError, ValueError, TypeError):
                    return  # lost/replaced/malformed: never unlink
                if current.get('owner_id') == self.owner_id:
                    self.path.unlink(missing_ok=True)
        finally:
            self.acquired = False
            self.owner_id = None
