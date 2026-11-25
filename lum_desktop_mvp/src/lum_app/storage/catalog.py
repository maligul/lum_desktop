from __future__ import annotations

import json
import threading
from time import monotonic
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lum_app.atomic import read_json
from lum_app.etl.resume_state import valid_batch_files
from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout, normalize_period
from lum_app.temporal import format_run_time
from lum_app.storage.query import ColumnInfo
from lum_app.storage.trash_inventory import valid_run_id, TrashSafetyError

VISIBLE_STATUSES = {"success", "partial", "stopped_partial"}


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


class RunCatalog:
    _snapshot_lock = threading.RLock()
    _snapshots: dict[str, tuple[float, list[RunInfo], str]] = {}

    def __init__(self, layout: RootLayout, *, cache_ttl: float = 0.0) -> None:
        self.layout = layout
        self.cache_ttl = max(0.0, float(cache_ttl))

    def invalidate_cache(self) -> None:
        with self._snapshot_lock:
            self._snapshots.pop(str(self.layout.run_manifests), None)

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
        if not self.cache_ttl:
            return True
        epoch = self._epoch()
        with self._snapshot_lock:
            entry = self._snapshots.get(str(self.layout.run_manifests))
            return entry is None or monotonic() - entry[0] >= self.cache_ttl or entry[2] != epoch

    def _read_all_runs(self) -> list[RunInfo]:
        if not self.layout.run_manifests.exists():
            return []
        runs = []
        tombstones = self._tombstone_ids()
        for path in self.layout.run_manifests.glob('*.json'):
            if path.stem in tombstones:
                continue
            try:
                data = read_json(path)
                runs.append(RunInfo.from_manifest(path, data))
            except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
        return runs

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
        tombstones = self._tombstone_ids()
        runs = [
            run for run in self._snapshot()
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
                             if ds == dataset and status in {'success', 'empty', 'skipped'})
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
