from __future__ import annotations

import json
import os
import threading
from time import monotonic
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lum_app.etl.outcomes import COMPLETED_STATUSES
from lum_app.atomic import read_json
from lum_app.etl.resume_state import valid_batch_files
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout, normalize_period
from lum_app.temporal import format_run_time
from lum_app.storage.query import ColumnInfo
from lum_app.storage.trash_inventory import valid_run_id, TrashSafetyError

VISIBLE_STATUSES = {"success", "partial", "stopped_partial"}

# v0.1.35: a parsed manifest is reused while its (mtime_ns, size) is unchanged.
# One directory listing replaces N SMB opens (~50 ms each on the shared root).
# Atomic manifest writes always replace the file, so a rewrite changes mtime.
# A periodic full re-read bounds any filesystem timestamp anomaly.
FULL_RESCAN_SECONDS = 300.0
_manifest_cache_lock = threading.Lock()
_manifest_cache: dict[str, dict[str, Any]] = {}
# One scanner per root at a time (v0.1.36): a concurrent caller waits and then
# reuses the parsed manifests instead of re-reading every file over SMB.
# Only worker/refresh threads scan; the GUI thread never calls _read_all_runs.
_scan_locks: dict[str, threading.Lock] = {}


def _scan_lock(key: str) -> threading.Lock:
    with _manifest_cache_lock:
        lock = _scan_locks.get(key)
        if lock is None:
            lock = _scan_locks[key] = threading.Lock()
        return lock


def reset_manifest_cache() -> None:
    """Test/diagnostic helper: forget every parsed manifest."""
    with _manifest_cache_lock:
        _manifest_cache.clear()


@dataclass(frozen=True, slots=True)
class RunInfo:
    run_id: str
    group: str
    period: str
    status: str
    extracted_at: str
    started_at: str
    finished_at: str | None
    error_count: int
    datasets: dict[str, dict[str, Any]]
    manifest_path: Path

    @classmethod
    def from_manifest(cls, path: Path, data: dict[str, Any]) -> RunInfo:
        return cls(
            run_id=str(data["run_id"]),
            group=str(data["group"]),
            period=str(data["period"]),
            status=str(data.get("status", "unknown")),
            extracted_at=str(data.get("extracted_at", "")),
            started_at=str(data.get("started_at", "")),
            finished_at=data.get("finished_at"),
            error_count=int(data.get("error_count", 0)),
            datasets=dict(data.get("datasets", {})),
            manifest_path=path,
        )

    @property
    def label(self) -> str:
        if self.status == "success":
            state = "Tamamlandı"
        elif self.status == "failed":
            state = f"Başarısız ({self.error_count} kayıtlı hata)"
        elif self.status == 'stopped_partial':
            state = 'Kullanıcı durdurdu - Eksik veri'
        elif self.status == 'stopped_empty':
            state = 'Kullanıcı durdurdu - Veri yok'
        else:
            state = f"Kısmi ({self.error_count} hata)"
        return f"{format_run_time(self.extracted_at, self.run_id)} — {state}"


class _BackgroundState:
    """Process-wide GUI snapshot for one shared root (v0.1.35)."""

    def __init__(self) -> None:
        self.runs: list[RunInfo] = []
        self.tombstones: set[str] = set()
        self.loaded_at: float | None = None
        self.stale = True
        self.refreshing = False
        self.pending = False
        self.fingerprint: object = None
        self.error: str | None = None
        self.listeners: list[Callable[[], None]] = []
        self.idle = threading.Event()
        self.idle.set()


def _fingerprint(runs: list[RunInfo]) -> object:
    return frozenset(
        (run.run_id, run.status, run.extracted_at, run.finished_at, run.error_count,
         tuple(sorted(run.datasets)))
        for run in runs
    )


class RunCatalog:
    _snapshot_lock = threading.RLock()
    _snapshots: dict[str, tuple[float, list[RunInfo], str]] = {}
    _bg_lock = threading.Lock()
    _bg_states: dict[str, _BackgroundState] = {}

    def __init__(self, layout: RootLayout, *, cache_ttl: float = 0.0,
                 background: bool = False) -> None:
        """``background=True`` (GUI): list/period/stale checks are memory-only.

        A single daemon thread per shared root refreshes the snapshot and
        notifies listeners. The GUI thread never performs shared-folder I/O
        or waits for a scan. Workers still revalidate through get()/files().
        """
        self.layout = layout
        self.cache_ttl = max(0.0, float(cache_ttl))
        self.background = bool(background)

    # ------------------------------------------------------------ background
    @classmethod
    def reset_background_state(cls) -> None:
        """Test helper: wait for in-flight scans, then forget GUI snapshots."""
        with cls._bg_lock:
            states = list(cls._bg_states.values())
        for state in states:
            state.idle.wait(5)
        with cls._bg_lock:
            cls._bg_states.clear()

    def _bg_state(self) -> _BackgroundState:
        key = str(self.layout.run_manifests)
        with self._bg_lock:
            state = self._bg_states.get(key)
            if state is None:
                state = self._bg_states[key] = _BackgroundState()
            return state

    def add_listener(self, callback: Callable[[], None]) -> None:
        """Called from the refresh thread when visible content changes."""
        state = self._bg_state()
        with self._bg_lock:
            if callback not in state.listeners:
                state.listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        state = self._bg_state()
        with self._bg_lock:
            if callback in state.listeners:
                state.listeners.remove(callback)

    def snapshot_ready(self) -> bool:
        return self._bg_state().loaded_at is not None

    def last_error(self) -> str | None:
        return self._bg_state().error

    def is_refreshing(self) -> bool:
        return self._bg_state().refreshing

    def wait_until_idle(self, timeout: float | None = None) -> bool:
        return self._bg_state().idle.wait(timeout)

    def request_refresh(self) -> None:
        """Start (or coalesce into) one background scan; never blocks."""
        state = self._bg_state()
        with self._bg_lock:
            if state.refreshing:
                state.pending = True
                return
            state.refreshing = True
            state.pending = False
            state.idle.clear()
        thread = threading.Thread(target=self._bg_refresh_loop, args=(state,),
                                  name='LUM-CatalogRefresh', daemon=True)
        thread.start()

    def refresh_if_stale(self) -> bool:
        if self.cache_is_stale():
            self.request_refresh()
            return True
        return False

    def _bg_refresh_loop(self, state: _BackgroundState) -> None:
        scanner = RunCatalog(self.layout)
        while True:
            notify = False
            try:
                tombstones = scanner._tombstone_ids()
                runs = scanner._read_all_runs()
                fingerprint = _fingerprint(runs)
                with self._bg_lock:
                    notify = (state.loaded_at is None or fingerprint != state.fingerprint
                              or state.error is not None)
                    state.runs, state.tombstones = runs, tombstones
                    state.fingerprint, state.error = fingerprint, None
                    state.loaded_at, state.stale = monotonic(), False
            except Exception as exc:  # keep the last good list visible
                with self._bg_lock:
                    notify = state.error != str(exc)
                    state.error = str(exc) or type(exc).__name__
                    state.stale = False
                    if state.loaded_at is None:
                        state.loaded_at = monotonic()
            if notify:
                with self._bg_lock:
                    listeners = list(state.listeners)
                for callback in listeners:
                    try:
                        callback()
                    except Exception:
                        pass
            with self._bg_lock:
                if not state.pending:
                    state.refreshing = False
                    state.idle.set()
                    return
                state.pending = False

    def _bg_snapshot(self) -> tuple[list[RunInfo], set[str]]:
        state = self._bg_state()
        if self.cache_is_stale():
            self.request_refresh()
        with self._bg_lock:
            return state.runs, state.tombstones

    # ---------------------------------------------------------------- cache
    def invalidate_cache(self) -> None:
        with self._snapshot_lock:
            self._snapshots.pop(str(self.layout.run_manifests), None)
        key = str(self.layout.run_manifests)
        with self._bg_lock:
            state = self._bg_states.get(key)
            if state is not None:
                state.stale = True
        if state is not None:
            self.request_refresh()

    def _epoch(self) -> str:
        marker = self.layout.locks / 'catalog-trash-epoch.json'
        if not marker.exists():
            return ''
        try:
            return str(read_json(marker)['epoch'])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise TrashSafetyError('Cop Kutusu katalog isaretleyicisi okunamiyor') from exc

    def _tombstone_ids(self) -> set[str]:
        folder = self.layout.trash / '_tombstones'
        if not folder.exists():
            return set()
        try:
            return {item.stem for item in folder.iterdir() if item.suffix == '.json'}
        except OSError as exc:
            raise TrashSafetyError('Cop Kutusu isaretleyicileri okunamiyor') from exc

    def cache_is_stale(self) -> bool:
        """Whether a visited GUI page should reload the manifest selectors."""
        if self.background:
            state = self._bg_state()
            loaded = state.loaded_at
            return (state.stale or loaded is None
                    or monotonic() - loaded >= max(self.cache_ttl, 0.5))
        if not self.cache_ttl:
            return True
        epoch = self._epoch()
        with self._snapshot_lock:
            entry = self._snapshots.get(str(self.layout.run_manifests))
            return entry is None or monotonic() - entry[0] >= self.cache_ttl or entry[2] != epoch

    def _scan_manifests(self, folder: Path, key: str) -> dict[str, tuple[int, int, RunInfo | None]]:
        with _manifest_cache_lock:
            state = _manifest_cache.get(key)
            full = state is None or monotonic() - state['full_at'] >= FULL_RESCAN_SECONDS
            previous = {} if full else dict(state['entries'])
            full_at = monotonic() if full else state['full_at']
        entries: dict[str, tuple[int, int, RunInfo | None]] = {}
        with os.scandir(folder) as iterator:
            for entry in iterator:
                if not entry.name.lower().endswith('.json'):
                    continue
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                signature = (stat.st_mtime_ns, stat.st_size)
                cached = previous.get(entry.name)
                if cached is not None and cached[:2] == signature:
                    entries[entry.name] = cached
                    continue
                path = folder / entry.name
                try:
                    info: RunInfo | None = RunInfo.from_manifest(path, read_json(path))
                except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
                    info = None  # unreadable now; re-read once it changes
                entries[entry.name] = (signature[0], signature[1], info)
        with _manifest_cache_lock:
            _manifest_cache[key] = {'entries': entries, 'full_at': full_at}
        return entries

    def _read_all_runs(self) -> list[RunInfo]:
        folder = self.layout.run_manifests
        if not folder.exists():
            return []
        tombstones = self._tombstone_ids()
        key = str(folder)
        with _scan_lock(key):
            entries = self._scan_manifests(folder, key)
        return [info for name, (_m, _s, info) in entries.items()
                if info is not None and Path(name).stem not in tombstones]

    def _snapshot(self) -> list[RunInfo]:
        if not self.cache_ttl:
            return self._read_all_runs()
        key = str(self.layout.run_manifests)
        epoch = self._epoch()
        with self._snapshot_lock:
            existing = self._snapshots.get(key)
            now = monotonic()
            if (existing is not None and now - existing[0] < self.cache_ttl
                    and existing[2] == epoch):
                return existing[1]
            runs = self._read_all_runs()
            self._snapshots[key] = (now, runs, epoch)
            return runs

    def list_runs(
        self,
        *,
        group: str | None = None,
        period: str | None = None,
        statuses: set[str] | None = None,
    ) -> list[RunInfo]:
        if period is not None:
            period = normalize_period(period)
        accepted = statuses if statuses is not None else VISIBLE_STATUSES
        if self.background:
            snapshot, tombstones = self._bg_snapshot()
        else:
            tombstones = self._tombstone_ids()
            snapshot = self._snapshot()
        runs = [
            run for run in snapshot
            if run.run_id not in tombstones
            and (group is None or run.group == group)
            and (period is None or run.period == period)
            and (not accepted or run.status in accepted)
        ]
        return sorted(runs, key=lambda item: (item.extracted_at, item.run_id), reverse=True)

    def periods(self, group: str) -> list[str]:
        return sorted({run.period for run in self.list_runs(group=group)}, reverse=True)

    def get(self, run_id: str) -> RunInfo:
        valid_run_id(run_id)
        if run_id in self._tombstone_ids():
            raise DatasetNotFoundError(f'Cekim Cop Kutusuna tasiniyor: {run_id}')
        path = self.layout.run_manifest_path(run_id)
        if path.is_symlink() or not path.is_file():
            raise DatasetNotFoundError(f"Çekim bulunamadı: {run_id}")
        return RunInfo.from_manifest(path, read_json(path))

    def latest(self, group: str, period: str) -> RunInfo:
        runs = self.list_runs(group=group, period=period,
                              statuses={'success', 'partial'})
        if not runs:
            raise DatasetNotFoundError(f"{group} / {period} için tamamlanmış çekim bulunamadı.")
        return runs[0]

    def files(self, run: RunInfo | str, dataset: str) -> list[Path]:
        """The run's files; local mirror copies where present (v0.1.50)."""
        info = self.get(run) if isinstance(run, str) else run
        shared = self.share_files(info, dataset)        # tombstone check first
        from lum_app.storage.mirror import default_mirror
        mirror = default_mirror()
        if mirror is None:
            return shared
        return [mirror.local_path(info, path) or path for path in shared]

    def share_files(self, run: RunInfo | str, dataset: str) -> list[Path]:
        """The run's files on the shared root (never the local mirror)."""
        info = self.get(run) if isinstance(run, str) else run
        if info.run_id in self._tombstone_ids() or not info.manifest_path.is_file():
            raise DatasetNotFoundError(f'Cekim silinmis veya tasiniyor: {info.run_id}')
        entries = info.datasets.get(dataset, {}).get("files", [])
        result = [self.layout.root / Path(str(item)) for item in entries]
        if not result:
            raise DatasetNotFoundError(
                f"{info.period} / {info.run_id} içinde '{dataset}' verisi bulunamadı."
            )
        return result

    @staticmethod
    def _merge_column_type(left: str, right: str) -> str:
        if left == right:
            return left
        numeric = {"BIGINT", "UBIGINT", "DOUBLE"}
        if left in numeric and right in numeric:
            return "DOUBLE"
        return "VARCHAR"

    def resolve_columns(
        self,
        runs: Iterable[RunInfo],
        datasets: Iterable[str],
    ) -> tuple[ColumnInfo, ...] | None:
        """Manifestteki şemaları birleştirir; eski manifestte yoksa fallback ister."""

        names: dict[str, str] = {}
        order: list[str] = []
        found_dataset = False
        for run in runs:
            for dataset in datasets:
                metadata = run.datasets.get(dataset)
                if not metadata or not metadata.get("files"):
                    continue
                found_dataset = True
                if metadata.get("schema_complete") is not True:
                    return None
                raw_columns = metadata.get("columns")
                if not isinstance(raw_columns, list) or not raw_columns:
                    return None
                for item in raw_columns:
                    if not isinstance(item, dict) or not item.get("name"):
                        return None
                    name = str(item["name"])
                    data_type = str(item.get("data_type", "VARCHAR"))
                    if name not in names:
                        names[name] = data_type
                        order.append(name)
                    else:
                        names[name] = self._merge_column_type(names[name], data_type)
        if not found_dataset:
            return None
        return tuple(ColumnInfo(name, names[name]) for name in order)

    def files_across_runs(self, group: str, period: str, dataset: str) -> list[Path]:
        files: list[Path] = []
        for run in reversed(self.list_runs(group=group, period=period)):
            try:
                files.extend(self.files(run, dataset))
            except DatasetNotFoundError:
                continue
        if not files:
            raise DatasetNotFoundError(f"{group} / {period} / {dataset} için veri yok.")
        return files

    def completed_source_ids(self, group: str, period: str, dataset: str) -> set[str]:
        """Ignore stale _completed_sources indexes; only verified batch files count."""
        completed: set[str] = set()
        runs = self.list_runs(group=group, period=period, statuses={'success', 'partial'})
        for run in runs:
            run_dir = self.layout.run_data_dir(group, period, run.run_id)
            outcomes: dict[tuple[str, str], str] = {}
            for batch_path in sorted((run_dir / '_batches').glob('*.json')):
                try:
                    batch = read_json(batch_path)
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    continue
                if not valid_batch_files(self.layout.root, batch, run_dir=run_dir):
                    continue
                for outcome in batch.get('outcomes', []):
                    key = (str(outcome.get('dataset')), str(outcome.get('source_id')))
                    outcomes[key] = str(outcome.get('status'))
            completed.update(source_id for (ds, source_id), status in outcomes.items()
                             if ds == dataset and status in COMPLETED_STATUSES)
        return completed

    def resolve_files(
        self,
        runs: Iterable[RunInfo],
        datasets: Iterable[str],
    ) -> list[Path]:
        files: list[Path] = []
        for run in runs:
            for dataset in datasets:
                try:
                    files.extend(self.files(run, dataset))
                except DatasetNotFoundError:
                    continue
        if not files:
            raise DatasetNotFoundError(
                "Seçilen çekim/veri türleri için Parquet dosyası bulunamadı."
            )
        return files
