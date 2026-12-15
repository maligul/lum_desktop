from __future__ import annotations

import getpass
import json
import shutil
import socket
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any
from zoneinfo import ZoneInfo

from lum_app import __version__
from lum_app.atomic import atomic_write_json, read_json
from lum_app.etl.writer import copy_file_atomic, parquet_columns, write_parquet_atomic
from lum_app.etl.checkpoint_writer import retry_transient
from lum_app.etl.outcomes import COMPLETED_STATUSES
from lum_app.etl.resume_state import validate_resume_identity, valid_batch_files, source_fingerprint
from lum_app.paths import RootLayout, normalize_period

ISTANBUL = ZoneInfo("Europe/Istanbul")


def new_run_id(group: str, period: str) -> str:
    # Grup ve dönem zaten üst klasörlerde ve manifestte tutuluyor. Bunları run_id
    # içinde tekrar etmek Windows'ta yol uzunluğunu gereksiz büyütüyordu.
    stamp = datetime.now(ISTANBUL).strftime("%Y%m%dT%H%M%S")
    return f"r-{stamp}-{uuid.uuid4().hex[:8]}"


class RunStore:
    """Parquet parçaları görünür olmadan önce batch manifestini tamamlar."""

    def __init__(
        self,
        layout: RootLayout,
        group: str,
        period: str,
        *,
        parameters: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> None:
        self.layout = layout
        self.group = group
        self.period = normalize_period(period)
        self.run_id = run_id or new_run_id(group, self.period)
        self.run_dir = layout.run_data_dir(group, self.period, self.run_id)
        self.batch_dir = self.run_dir / "_batches"
        self.manifest_path = layout.run_manifest_path(self.run_id)
        self.extracted_at = datetime.now(ISTANBUL).isoformat(timespec="microseconds")
        self._resuming = run_id is not None
        if run_id is not None:
            if not self.manifest_path.is_file():
                raise ValueError(f'Devam edilecek cekim bulunamadi: {run_id}')
            # IMPORTANT: validate before mkdir or refresh_manifest writes anything.
            previous = read_json(self.manifest_path)
            validate_resume_identity(previous, self.run_id, self.group, self.period, parameters)
            self.manifest = previous
            self.extracted_at = str(self.manifest["extracted_at"])
            self._latest_outcomes: dict[tuple[str, str], dict[str, Any]] = {}
            self.refresh_manifest(persist=False)
        else:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            self.batch_dir.mkdir(parents=True, exist_ok=True)
            self.manifest: dict[str, Any] = {
                "schema_version": 1,
                "app_version": __version__,
                "run_id": self.run_id,
                "group": self.group,
                "period": self.period,
                "status": "running",
                "started_at": datetime.now(UTC).isoformat(),
                "finished_at": None,
                "extracted_at": self.extracted_at,
                "created_by": getpass.getuser(),
                "host": socket.gethostname(),
                "parameters": parameters or {},
                "datasets": {},
                "error_count": 0,
            }
            self._latest_outcomes = {}
            atomic_write_json(self.manifest_path, self.manifest)

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.layout.root).as_posix()

    def _batch_manifests(self) -> list[dict[str, Any]]:
        manifests: list[dict[str, Any]] = []
        for path in sorted(self.batch_dir.glob("*.json")):
            try:
                batch = read_json(path)
                if valid_batch_files(self.layout.root, batch, run_dir=self.run_dir):
                    manifests.append(batch)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
        return manifests

    def completed_keys(self) -> set[tuple[str, str]]:
        return {
            key
            for key, outcome in self._latest_outcomes.items()
            if outcome.get("status") in COMPLETED_STATUSES
        }

    @staticmethod
    def _merge_columns(
        current: list[dict[str, str]], incoming: list[dict[str, str]]
    ) -> list[dict[str, str]]:
        merged: dict[str, str] = {
            str(item["name"]): str(item.get("data_type", "VARCHAR"))
            for item in current
            if item.get("name")
        }
        order = list(merged)
        for item in incoming:
            name = str(item.get("name", ""))
            if not name:
                continue
            data_type = str(item.get("data_type", "VARCHAR"))
            if name not in merged:
                merged[name] = data_type
                order.append(name)
            elif merged[name] != data_type:
                # union_by_name farklı batchlerde tipi genişletebilir; VARCHAR her
                # değeri filtreleyebilen güvenli ortak gösterimdir.
                merged[name] = "VARCHAR"
        return [{"name": name, "data_type": merged[name]} for name in order]

    def _apply_batch(self, batch: dict[str, Any]) -> None:
        datasets = self.manifest.setdefault("datasets", {})
        for dataset, entries in batch.get("files", {}).items():
            target = datasets.setdefault(
                dataset,
                {"rows": 0, "files": [], "columns": [], "schema_complete": True},
            )
            target.setdefault("columns", [])
            target.setdefault("schema_complete", False)
            for entry in entries:
                target["rows"] = int(target.get("rows", 0)) + int(entry.get("rows", 0))
                target.setdefault("files", []).append(entry["path"])
                target["columns"] = self._merge_columns(
                    list(target.get("columns", [])), list(entry.get("columns", []))
                )
                if not entry.get("columns"):
                    target["schema_complete"] = False
        error_count = int(self.manifest.get("error_count", 0))
        for outcome in batch.get("outcomes", []):
            key = (str(outcome.get("dataset")), str(outcome.get("source_id")))
            previous = self._latest_outcomes.get(key)
            if previous is not None and previous.get("status") == "error":
                error_count -= 1
            if outcome.get("status") == "error":
                error_count += 1
            self._latest_outcomes[key] = outcome
        self.manifest["error_count"] = error_count

    def commit_batch(
        self,
        datasets: dict[str, list[dict[str, Any]]],
        outcomes: list[dict[str, Any]],
        *,
        batch_name: str | None = None,
        staging_dir: Path | None = None,
        timings: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        batch_name = batch_name or uuid.uuid4().hex
        if (self.batch_dir / f"{batch_name}.json").exists():
            raise ValueError(f"Batch zaten mevcut: {batch_name}")
        files: dict[str, list[dict[str, Any]]] = {}
        local_batch = None
        if staging_dir is not None:
            staging_dir.mkdir(parents=True, exist_ok=True)
            local_batch = Path(tempfile.mkdtemp(prefix="lum-", dir=staging_dir))
            atomic_write_json(local_batch / "recovery.json", {
                "run_id": self.run_id, "batch_name": batch_name,
                "common_root": str(self.layout.root), "outcomes": outcomes,
            })
        for dataset, rows in datasets.items():
            if not rows:
                continue
            target = self.run_dir / dataset / f"batch={batch_name}" / "part-00000.parquet"
            write_target = local_batch / f"{dataset}.parquet" if local_batch else target
            step_started = perf_counter()
            metadata = {
                "_lum_run_id": self.run_id,
                "_lum_extracted_at": self.extracted_at,
                "_lum_period": self.period,
                "_lum_dataset": dataset,
            }
            # Without staging this writes straight to the share: retry blips.
            row_count = retry_transient(
                lambda: write_parquet_atomic(write_target, rows, metadata=metadata))
            columns = retry_transient(lambda: parquet_columns(write_target))
            if timings is not None:
                timings["parquet_seconds"] = timings.get("parquet_seconds", 0.0) + (
                    perf_counter() - step_started
                )
            if local_batch:
                step_started = perf_counter()
                retry_transient(lambda: copy_file_atomic(write_target, target))
                if timings is not None:
                    timings["copy_seconds"] = timings.get("copy_seconds", 0.0) + (
                        perf_counter() - step_started
                    )
            files.setdefault(dataset, []).append(
                {
                    "path": self._relative(target),
                    "rows": row_count,
                    "columns": columns,
                }
            )
        batch_manifest = {
            "batch_name": batch_name,
            "committed_at": datetime.now(UTC).isoformat(),
            "files": files,
            "outcomes": outcomes,
        }
        step_started = perf_counter()
        retry_transient(lambda: atomic_write_json(self.batch_dir / f"{batch_name}.json", batch_manifest))
        # Önceki sürüm her checkpointte bütün eski batch JSON'larını yeniden okuyordu.
        # Özellikle ağ diskinde bu O(n²) davranışa dönüşüyordu. Yeni batch yalnızca
        # bellekteki manifest durumuna eklenir; tam tarama sadece resume sırasında olur.
        self._apply_batch(batch_manifest)
        if files.get('approved_meter'):
            # New raw bytes invalidate any previous derived snapshot immediately.
            derived = self.manifest.setdefault('derived_generations', {})
            if derived.get('approved_meter_normalized') or 'approved_meter_normalized' in self.manifest.get('datasets', {}):
                derived['approved_meter_normalized'] = {
                    'generation': None, 'invalidated': True,
                }
                self.manifest.get('datasets', {}).pop('approved_meter_normalized', None)
                self._latest_outcomes = {
                    key: value for key, value in self._latest_outcomes.items()
                    if key[0] != 'approved_meter_normalized'
                }
        retry_transient(lambda: atomic_write_json(self.manifest_path, self.manifest))
        if timings is not None:
            timings["manifest_seconds"] = timings.get("manifest_seconds", 0.0) + (
                perf_counter() - step_started
            )
        if local_batch:
            shutil.rmtree(local_batch, ignore_errors=True)
        return batch_manifest

    def publish_derived_generation(
        self, dataset: str, generation: str,
        staged_batches: list[dict[str, Any]], *, source_fingerprint: str,
    ) -> None:
        """Atomically switch the entire derived dataset snapshot (never append)."""
        if dataset != 'approved_meter_normalized':
            raise ValueError('Only approved_meter_normalized is supported')
        from lum_app.etl.resume_state import source_fingerprint as calculate_fingerprint
        raw = self.manifest.get('datasets', {}).get('approved_meter', {}).get('files', [])
        if calculate_fingerprint(raw) != source_fingerprint:
            raise ValueError('Source raw batch fingerprint changed during normalization')
        if self.manifest.get('status') != 'running':
            raise ValueError('Cannot publish derived data to stopped/finished run')
        all_entries = []
        all_outcomes = []
        for staged in staged_batches:
            all_entries.extend(staged.get('files', []))
            all_outcomes.extend(staged.get('outcomes', []))
        batch = {
            'batch_name': f'derived-{generation}',
            'committed_at': datetime.now(UTC).isoformat(),
            'derived_generation': generation,
            'files': {dataset: all_entries},
            'outcomes': all_outcomes,
        }
        if not valid_batch_files(self.layout.root, batch, run_dir=self.run_dir):
            raise ValueError('Uncommitted/missing derived partition file')
        batch_path = self.batch_dir / f'derived-{generation}.json'
        if batch_path.exists():
            raise ValueError('Derived generation already exists')
        atomic_write_json(batch_path, batch)
        self.manifest.setdefault('derived_generations', {})[dataset] = {
            'generation': generation, 'source_fingerprint': source_fingerprint,
        }
        self.refresh_manifest(persist=False)
        atomic_write_json(self.manifest_path, self.manifest)

    def begin_resume(
        self, *, expected_group: str, expected_period: str,
        expected_parameters: dict[str, Any],
    ) -> None:
        """Publish running only after checking unchanged original identity/files."""
        validate_resume_identity(self.manifest, self.run_id, expected_group,
                                 normalize_period(expected_period), expected_parameters)
        allowed = {'stopped_partial', 'stopped_empty', 'failed', 'partial', 'running'}
        if self.manifest.get('status') not in allowed:
            raise ValueError(f"Cekim devam edilebilir durumda degil: {self.manifest.get('status')}")
        self.refresh_manifest(persist=False)
        self.manifest.setdefault('events', []).append({
            'event': 'resume', 'at': datetime.now(UTC).isoformat(),
            'previous_status': self.manifest.get('status'),
        })
        self.manifest['status'] = 'running'
        self.manifest['finished_at'] = None
        atomic_write_json(self.manifest_path, self.manifest)

    def refresh_manifest(self, *, persist: bool = True) -> None:
        datasets: dict[str, dict[str, Any]] = {}
        latest_outcomes: dict[tuple[str, str], dict[str, Any]] = {}
        batches = sorted(
            self._batch_manifests(),
            key=lambda item: str(item.get("committed_at", "")),
        )
        raw_entries = [entry for batch in batches
                       for entry in batch.get('files', {}).get('approved_meter', [])]
        active = self.manifest.get('derived_generations', {}).get('approved_meter_normalized')
        if active and active.get('generation') and active.get('source_fingerprint') != source_fingerprint(raw_entries):
            active = {'generation': None, 'invalidated': True}
            self.manifest.setdefault('derived_generations', {})['approved_meter_normalized'] = active
        for batch in batches:
            for dataset, entries in batch.get("files", {}).items():
                if dataset == 'approved_meter_normalized':
                    if active is None and batch.get('derived_generation'):
                        continue  # crash before derived generation pointer publication
                    if active is not None and (not active.get('generation') or
                       batch.get('derived_generation') != active['generation']):
                        continue
                target = datasets.setdefault(
                    dataset,
                    {"rows": 0, "files": [], "columns": [], "schema_complete": True},
                )
                for entry in entries:
                    target["rows"] += int(entry.get("rows", 0))
                    target["files"].append(entry["path"])
                    target["columns"] = self._merge_columns(
                        target["columns"], list(entry.get("columns", []))
                    )
                    if not entry.get("columns"):
                        target["schema_complete"] = False
            for outcome in batch.get("outcomes", []):
                dataset = str(outcome.get('dataset'))
                if dataset == 'approved_meter_normalized':
                    if active is None and batch.get('derived_generation'):
                        continue
                    if active is not None and (not active.get('generation') or
                       batch.get('derived_generation') != active['generation']):
                        continue
                key = (dataset, str(outcome.get("source_id")))
                latest_outcomes[key] = outcome
        self._latest_outcomes = latest_outcomes
        self.manifest["datasets"] = datasets
        self.manifest["error_count"] = sum(
            1 for outcome in latest_outcomes.values() if outcome.get("status") == "error"
        )
        if persist:
            atomic_write_json(self.manifest_path, self.manifest)

    def finish(self, *, fatal_error: str | None = None,
               stop_requested_at: str | None = None) -> dict[str, Any]:
        if fatal_error:
            status = 'failed'
            self.manifest['fatal_error'] = fatal_error
        elif stop_requested_at:
            usable = any(
                int(metadata.get('rows', 0)) > 0
                for dataset, metadata in self.manifest.get('datasets', {}).items()
                if dataset not in {'errors', 'input_rejects', 'tax_groups'}
            )
            status = 'stopped_partial' if usable else 'stopped_empty'
            stopped_at = datetime.now(UTC).isoformat()
            self.manifest['stop_requested_at'] = stop_requested_at
            self.manifest['stopped_at'] = stopped_at
            self.manifest.setdefault('events', []).append({
                'event': 'stop', 'at': stopped_at, 'requested_at': stop_requested_at,
            })
        elif self.manifest.get('error_count', 0):
            status = 'partial'
        else:
            status = 'success'
        self.manifest['status'] = status
        self.manifest['finished_at'] = datetime.now(UTC).isoformat()
        completed_by_dataset: dict[str, list[str]] = {}
        for (dataset, source_id), outcome in self._latest_outcomes.items():
            if outcome.get("status") in COMPLETED_STATUSES:
                completed_by_dataset.setdefault(dataset, []).append(source_id)
        try:
            atomic_write_json(
                self.run_dir / "_completed_sources.json",
                {
                    "schema_version": 1,
                    "run_id": self.run_id,
                    "datasets": {
                        dataset: sorted(source_ids)
                        for dataset, source_ids in completed_by_dataset.items()
                    },
                },
            )
        except OSError:
            # İndeks yalnız sonraki missing kontrolünü hızlandırır. Yazılamaması
            # çekimi başarısız yapmaz; katalog batch JSON fallback'ini kullanır.
            pass
        atomic_write_json(self.manifest_path, self.manifest)
        return self.manifest
