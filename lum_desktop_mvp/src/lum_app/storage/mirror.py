"""Local mirror of completed runs (v0.1.50).

Reading Parquet over the SMB share ran at ~1 MB/s with ~0.4 s per file open on
the user's PC (21.12); a plain sequential copy ran at ~2 MB/s and the same
query on local copies took 0.1 s. So completed runs are copied once to
``<local_cache>/mirror/<run_id>/<path relative to the root>`` and
``RunCatalog.files()`` returns the local copy when it is there.

Rules:
  * A file is used only after it was copied completely: ``<name>.part`` is
    renamed into place after its size matched the share file's size.
  * A completed run does not change; if its manifest changes anyway (size or
    mtime), the whole run folder is treated as stale. The manifest is stat'ed at
    most once per minute per run.
  * Nothing is written to the shared root (copying takes the normal read lease).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Callable, Iterable

from lum_app.errors import LumError

CHUNK = 8 * 1024 * 1024
STAMP_FILE = '.manifest'
USED_FILE = '.used'
STAMP_TTL = 60.0

_default: 'LocalMirror | None' = None


def set_default_mirror(mirror: 'LocalMirror | None') -> None:
    global _default
    _default = mirror


def default_mirror() -> 'LocalMirror | None':
    return _default


def configure_mirror(config) -> 'LocalMirror | None':
    """Process-wide mirror from [desktop] mirror_enabled / mirror_max_gb (None when off)."""
    if not config.desktop.mirror_enabled:
        set_default_mirror(None)
        return None
    mirror = LocalMirror(config.local_cache, max_bytes=int(float(config.desktop.mirror_max_gb) * 10**9))
    set_default_mirror(mirror)
    return mirror


class MirrorError(LumError):
    """Copying to the local cache failed (Turkish message)."""


@dataclass
class EnsureResult:
    copied_files: int = 0
    copied_bytes: int = 0
    skipped_existing: int = 0
    seconds: float = 0.0
    cancelled: bool = False


def _stamp(path: Path) -> list[int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return [stat.st_size, stat.st_mtime_ns]


class LocalMirror:
    def __init__(self, cache_dir: Path, *, max_bytes: int) -> None:
        self.root = Path(cache_dir) / 'mirror'
        self.max_bytes = int(max_bytes)
        self._lock = threading.RLock()
        self._valid: dict[str, tuple[float, bool]] = {}
        self._used: dict[str, float] = {}

    # ------------------------------------------------------------------ lookup
    def _run_dir(self, run_id: str) -> Path:
        return self.root / run_id

    def _relative(self, run, share_path: Path) -> Path:
        manifest = Path(run.manifest_path)
        # <root>/manifests/runs/<id>.json → the layout root is two levels up
        root = manifest.parent.parent.parent
        try:
            return Path(share_path).relative_to(root)
        except ValueError:
            return Path(Path(share_path).name)

    def forget_stamps(self) -> None:
        with self._lock:
            self._valid.clear()

    def _run_valid(self, run) -> bool:
        now = time.monotonic()
        with self._lock:
            cached = self._valid.get(run.run_id)
            if cached and now - cached[0] < STAMP_TTL:
                return cached[1]
        stamp_path = self._run_dir(run.run_id) / STAMP_FILE
        try:
            stored = json.loads(stamp_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            stored = None
        valid = stored is not None and stored == _stamp(Path(run.manifest_path))
        with self._lock:
            self._valid[run.run_id] = (now, valid)
        return valid

    def local_path(self, run, share_path: Path) -> Path | None:
        if not self._run_valid(run):
            return None
        local = self._run_dir(run.run_id) / self._relative(run, share_path)
        if not local.is_file():
            return None
        self._touch(run.run_id)
        return local

    def _touch(self, run_id: str) -> None:
        now = time.monotonic()
        if now - self._used.get(run_id, -STAMP_TTL) < STAMP_TTL:
            return
        self._used[run_id] = now
        try:
            (self._run_dir(run_id) / USED_FILE).touch()
        except OSError:
            pass

    def missing(self, catalog, runs: Iterable, datasets: Iterable[str]) -> list[tuple[object, str, Path]]:
        found = []
        for run in runs:
            for dataset in datasets:
                if dataset not in run.datasets:
                    continue
                for share in catalog.share_files(run, dataset):
                    if self.local_path(run, share) is None:
                        found.append((run, dataset, share))
        return found

    # ------------------------------------------------------------------ copy
    def _open_target(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        return open(path, 'wb')

    def _chunk_done(self, done: int, total: int, text: str, progress) -> None:
        progress(done, total, text)

    def ensure(self, catalog, layout, runs, datasets, *, cancel: threading.Event,
               progress: Callable[[int, int, str], None], lease: bool = True) -> EnsureResult:
        """Copy missing files. lease=False only for read-only diagnosis (a lease is a file on the share)."""
        from contextlib import nullcontext
        from lum_app.storage.run_use import run_read_lease
        runs = list(runs)
        datasets = list(datasets)
        started = time.perf_counter()
        result = EnsureResult()
        for run in runs:
            if not self._run_valid(run):
                self._reset_run(run)
        work = self.missing(catalog, runs, datasets)
        all_files = sum(len(catalog.share_files(r, d)) for r in runs for d in datasets if d in r.datasets)
        result.skipped_existing = all_files - len(work)
        sizes = []
        for _run, _dataset, share in work:
            try:
                sizes.append(share.stat().st_size)
            except OSError:
                sizes.append(0)
        total = sum(sizes)
        done = 0
        guard = (run_read_lease(layout, tuple(dict.fromkeys(r.run_id for r in runs))) if lease
                 else nullcontext())
        with guard:
            for (run, _dataset, share), size in zip(work, sizes):
                if cancel.is_set():
                    result.cancelled = True
                    break
                target = self._run_dir(run.run_id) / self._relative(run, share)
                partial = target.with_name(target.name + '.part')
                try:
                    with open(share, 'rb') as source, self._open_target(partial) as sink:
                        while True:
                            block = source.read(CHUNK)
                            if not block:
                                break
                            sink.write(block)
                            done += len(block)
                            self._chunk_done(done, total, share.name, progress)
                            if cancel.is_set():
                                break
                    if cancel.is_set():
                        partial.unlink(missing_ok=True)
                        result.cancelled = True
                        break
                    if partial.stat().st_size != size:
                        partial.unlink(missing_ok=True)
                        raise MirrorError(f'Yerel önbelleğe kopyalanamadı: {share.name} boyutu tutmadı '
                                          '(dosya kopyalanırken değişti mi?).')
                    os.replace(partial, target)
                except MirrorError:
                    raise
                except OSError as exc:
                    partial.unlink(missing_ok=True)
                    raise MirrorError(f'Yerel önbelleğe kopyalanamadı: {share.name}: '
                                      f'{exc.strerror or exc}') from exc
                result.copied_files += 1
                result.copied_bytes += size
            for run in runs:
                self._write_stamp(run)
        result.seconds = time.perf_counter() - started
        progress(total if not result.cancelled else done, total, 'Bitti')
        return result

    def _reset_run(self, run) -> None:
        shutil.rmtree(self._run_dir(run.run_id), ignore_errors=True)
        with self._lock:
            self._valid.pop(run.run_id, None)

    def _write_stamp(self, run) -> None:
        folder = self._run_dir(run.run_id)
        if not folder.is_dir():
            return
        stamp = _stamp(Path(run.manifest_path))
        if stamp is None:
            return
        (folder / STAMP_FILE).write_text(json.dumps(stamp), encoding='utf-8')
        (folder / USED_FILE).touch()
        with self._lock:
            self._valid.pop(run.run_id, None)

    # ------------------------------------------------------------------ housekeeping
    def _folders(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return [p for p in self.root.iterdir() if p.is_dir()]

    @staticmethod
    def _bytes(folder: Path) -> tuple[int, int]:
        files = [p for p in folder.rglob('*') if p.is_file() and not p.name.startswith('.')]
        return len(files), sum(p.stat().st_size for p in files)

    def usage(self) -> dict:
        runs = files = size = 0
        for folder in self._folders():
            count, total = self._bytes(folder)
            runs, files, size = runs + 1, files + count, size + total
        return {'runs': runs, 'files': files, 'bytes': size}

    def prune(self, catalog) -> int:
        known = {r.run_id for r in catalog.list_runs()}
        freed = 0
        folders = []
        for folder in self._folders():
            _count, size = self._bytes(folder)
            if folder.name not in known:
                shutil.rmtree(folder, ignore_errors=True)
                freed += size
            else:
                used = folder / USED_FILE
                folders.append((used.stat().st_mtime if used.exists() else 0.0, folder, size))
        total = sum(size for _m, _f, size in folders)
        for _mtime, folder, size in sorted(folders, key=lambda item: item[0]):
            if total <= self.max_bytes:
                break
            shutil.rmtree(folder, ignore_errors=True)
            total -= size
            freed += size
        self.forget_stamps()
        return freed

    def clear(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        self.forget_stamps()
