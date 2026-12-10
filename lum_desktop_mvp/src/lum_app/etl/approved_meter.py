from __future__ import annotations

import time
import hashlib
import json
import traceback
from tempfile import TemporaryDirectory
from pathlib import Path
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any

import pandas as pd

from lum_app.api.client import ApiClient
from lum_app.api.environment import validate_cas_service_environment
from lum_app.atomic import FileLock
from lum_app.config import AppConfig
from lum_app.errors import ConfigurationError, DatasetNotFoundError
from lum_app.etl.checkpoint_writer import CheckpointWriter, staging_dir_for
from lum_app.etl.concurrency import bounded_parallel_map
from lum_app.etl.cancellation import CancellationToken, CancellationRequested
from lum_app.etl.resume_state import source_fingerprint
from lum_app.etl.writer import parquet_columns, write_parquet_atomic
from lum_app.etl.helpers import chunks, distinct_pairs, meter_id_from_eic
from lum_app.etl.meter_normalize import normalize_approved_meter_frame
from lum_app.etl.meter_output_paths import normalized_partition_target
from lum_app.etl.meter_staging import (
    stage_meter_partitions, partition_files, verify_staged_partitions,
)
from lum_app.etl.meter_requests import (
    MeterRequestTask,
    build_approved_meter_payload,
    fetch_approved_meter_task,
    pending_meter_tasks,
)
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout, normalize_period, period_timestamp
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.run_use import run_read_lease
from lum_app.storage.query import QueryEngine

ProgressCallback = Callable[[int, int, str], None]


def _pair_values(value: Any) -> tuple[Any, Any]:
    """Hem {key,value}/{id,name} objelerini hem iki elemanlı listeleri açar."""

    if isinstance(value, dict):
        identifier = value.get("id", value.get("key"))
        name = value.get("name", value.get("value", value.get("label")))
        if identifier is not None or name is not None:
            return identifier, name
        values = list(value.values())
        values.extend([None, None])
        return values[0], values[1]
    if isinstance(value, (list, tuple)):
        values = list(value)
        values.extend([None, None])
        return values[0], values[1]
    return value, None


def enrich_approved_meter_record(record: dict[str, Any]) -> dict[str, Any]:
    """Kullanışlı kolonları ekler; filtrelenebilir ham alt objeleri silmez."""

    row = dict(record)
    if "organization" in row:
        row["org_id"], row["org_name"] = _pair_values(row.get("organization"))
    if "meterReadingCompany" in row:
        (
            row["SAYAC OKUYAN KURUM ID"],
            row["SAYAC OKUYAN KURUM AD"],
        ) = _pair_values(row.get("meterReadingCompany"))
    # Her satırda aynı kolon bulunsun: Parquet şeması ilk ham satırda
    # readingType olmasa bile sonraki satırların anahtarını korusun.
    row["Okuma Tipi"], _reading_type_value = _pair_values(row.get("readingType"))
    if "usageType" in row:
        (
            row["Sayac Kullanım Tipi Key"],
            row["Sayac Kullanım Tipi"],
        ) = _pair_values(row.get("usageType"))
    return row


class ApprovedMeterPipeline:
    """Üretim/tüketim EIC'lerinden SOK sayaç isteklerini oluşturup normalleştirir."""

    def __init__(self, config: AppConfig, layout: RootLayout, client: ApiClient) -> None:
        self.config = config
        self.layout = layout
        self.client = client
        self.catalog = RunCatalog(layout)
        self.query_engine = QueryEngine()

    def run(
        self,
        period: str,
        *,
        meter_pairs: Sequence[tuple[Any, Any]] | None = None,
        resume_run_id: str | None = None,
        progress: ProgressCallback | None = None,
        cancellation: CancellationToken | None = None,
    ) -> dict[str, Any]:
        period = normalize_period(period)
        self.config.require_urls("approved_meter_url")
        validate_cas_service_environment(
            self.config.auth.cas_url, self.config.services.approved_meter_url,
        )
        # Fail invalid CAS credentials before a potentially lengthy SMB scan.
        if isinstance(self.client, ApiClient):
            if progress:
                progress(0, 0, 'Onaylı sayaç: CAS/TGT kimlik doğrulaması yapılıyor.')
            if cancellation is not None:
                cancellation.raise_if_requested()
            self.client.tgt_provider.get()
        if progress:
            progress(0, 0, "Onaylı sayaç: ortak klasör kilidi kontrol ediliyor.")
        lock_path = self.layout.locks / f"approved_meter_{period}.lock"
        with FileLock(lock_path, timedelta(hours=self.config.etl.lock_stale_hours)):
            if cancellation is not None and isinstance(self.client, ApiClient):
                self.client._cancellation = cancellation
            original_params: dict[str, Any] | None = None
            if resume_run_id:
                previous = self.catalog.get(resume_run_id)
                if previous.group != 'approved_meter' or previous.period != period:
                    raise ValueError('Devam edilecek sayac cekiminin grubu/donemi farkli')
                from lum_app.atomic import read_json
                original_params = read_json(previous.manifest_path).get('parameters', {})
            if meter_pairs is None:
                # Pin original upstream run; never silently jump to a newer summary.
                source_id = (
                    original_params.get('summary_run_id') if original_params is not None
                    else self.catalog.latest('monthly_summary', period).run_id
                )
                if not source_id:
                    raise ValueError('Eski cekimde sabit ozet Run ID yok; otomatik devam guvenli degil')
                if resume_run_id:
                    # Reject a deleted/trashed/incomplete pinned upstream BEFORE
                    # changing the stopped run's manifest back to `running`.
                    source_run = self.catalog.get(source_id)
                    if (source_run.group != 'monthly_summary' or
                            source_run.period != period or
                            source_run.status not in {'success', 'partial'}):
                        raise ValueError(f'Sabitlenen özet kaynak devam için uygun değil: {source_id}')
                params = {
                    'pipeline': 'approved_meter', 'request_source': 'monthly_summary',
                    'isLastVersion': True, 'version': None, 'summary_run_id': source_id,
                }
            else:
                pairs_key = sorted((str(mrc), str(eic)) for mrc, eic in meter_pairs)
                digest = hashlib.sha256(json.dumps(pairs_key, ensure_ascii=False).encode('utf-8')).hexdigest()
                params = {
                    'pipeline': 'approved_meter', 'request_source': 'supplied_pairs',
                    'isLastVersion': True, 'version': None, 'input_fingerprint': digest,
                }
            store = RunStore(self.layout, 'approved_meter', period,
                             parameters=params, run_id=resume_run_id)
            if resume_run_id:
                store.begin_resume(expected_group='approved_meter', expected_period=period,
                                   expected_parameters=params)
            try:
                if progress:
                    progress(0, 0, "Onaylı sayaç: istek listesi hazırlanıyor.")
                pairs = (list(meter_pairs) if meter_pairs is not None
                         else self._pairs_from_summary(period, source_id, progress=progress))
                if cancellation is not None:
                    cancellation.raise_if_requested()
                if progress:
                    progress(0, 0, f"{len(pairs):,} kaynak eşlemesi sayaç ID gruplarına ayrılıyor.")
                tasks, rejects = self._build_tasks(pairs)
                self._fetch_tasks(store, tasks, rejects, progress, cancellation)
                if cancellation is not None and cancellation.requested:
                    return store.finish(stop_requested_at=cancellation.requested_at)
                self._normalize_run(store, progress, cancellation)
                return store.finish(stop_requested_at=(cancellation.requested_at if cancellation and cancellation.requested else None))
            except CancellationRequested:
                return store.finish(stop_requested_at=cancellation.requested_at if cancellation else None)
            except Exception as exc:
                store.finish(fatal_error=str(exc))
                raise

    def _pairs_from_summary(
        self, period: str, source_run_id: str | None = None,
        *, progress: ProgressCallback | None = None,
    ) -> list[tuple[Any, Any]]:
        run = (self.catalog.get(source_run_id) if source_run_id
               else self.catalog.latest('monthly_summary', period))
        if run.group != 'monthly_summary' or run.period != period or run.status not in {'success', 'partial'}:
            raise ValueError('Sabit aylik ozet cekimi yok, farkli donemde veya tamamlanmamis')
        with run_read_lease(self.layout, (run.run_id,)):
            mrc_column = self.config.columns.meter_reading_company_id
            pairs: list[tuple[Any, Any]] = []
            for dataset, eic_column in (
                ("production", self.config.columns.production_eic),
                ("consumption", self.config.columns.consumption_eic),
            ):
                try:
                    files = self.catalog.files(run, dataset)
                except DatasetNotFoundError:
                    continue
                if progress:
                    progress(0, 0, f"Onaylı sayaç kaynakları: {dataset} Parquet kimlikleri taranıyor.")
                pairs.extend(distinct_pairs(files, mrc_column, eic_column))
                if progress:
                    progress(0, 0, f"{dataset} tarandı; toplam {len(pairs):,} kaynak eşlemesi.")
            if not pairs:
                raise ConfigurationError(
                    "Onaylı sayaç istek listesi üretilemedi. Son LÜM özet çekiminde "
                    "production/consumption ile meterReadingCompanyId ve uniqueId/eic "
                    "alanlarını kontrol edin."
                )
            return pairs

    def _build_tasks(
        self,
        pairs: Sequence[tuple[Any, Any]],
    ) -> tuple[list[MeterRequestTask], list[dict[str, Any]]]:
        grouped: dict[int, set[int]] = defaultdict(set)
        rejects: list[dict[str, Any]] = []
        for raw_mrc, raw_eic in dict.fromkeys(pairs):
            try:
                mrc_id = int(raw_mrc)
            except (TypeError, ValueError, OverflowError):
                rejects.append(
                    {
                        "meterReadingCompanyId": raw_mrc,
                        "uniqueId/eic": raw_eic,
                        "reason": "meterReadingCompanyId sayıya çevrilemedi",
                    }
                )
                continue
            meter_id = meter_id_from_eic(raw_eic)
            if meter_id is None:
                rejects.append(
                    {
                        "meterReadingCompanyId": mrc_id,
                        "uniqueId/eic": raw_eic,
                        "reason": "40Z EIC değerinden meterId üretilemedi",
                    }
                )
                continue
            grouped[mrc_id].add(meter_id)

        size = max(1, self.config.etl.approved_meter_batch_size)
        tasks: list[MeterRequestTask] = []
        for mrc_id in sorted(grouped):
            tasks.extend(
                MeterRequestTask(mrc_id, tuple(batch))
                for batch in chunks(sorted(grouped[mrc_id]), size)
            )
        if not tasks:
            raise ConfigurationError(
                "Geçerli meterReadingCompanyId + meterId istek grubu oluşmadı."
            )
        return tasks, rejects

    def _fetch_tasks(
        self,
        store: RunStore,
        tasks: list[MeterRequestTask],
        rejects: list[dict[str, Any]],
        progress: ProgressCallback | None,
        cancellation: CancellationToken | None = None,
    ) -> None:
        completed_keys = store.completed_keys()
        pending = pending_meter_tasks(tasks, completed_keys)
        total = len(pending)
        progress_every = max(1, total // 200) if total else 1
        id_parameter = self.config.services.approved_meter_ids_parameter

        if rejects and ("input_rejects", "__meter_input__") not in completed_keys:
            for row in rejects:
                row.setdefault("_lum_source_id", str(row.get("uniqueId/eic", "")))
            store.commit_batch(
                {"input_rejects": rejects},
                [
                    {
                        "dataset": "input_rejects",
                        "source_id": "__meter_input__",
                        "status": "success",
                        "row_count": len(rejects),
                    }
                ],
                batch_name="000000-input-rejects",
            )

        def fetch(task: MeterRequestTask):
            def request_ids(
                meter_ids: tuple[int, ...], *, last_version: bool | None = True,
            ) -> list[dict[str, Any]]:
                try:
                    return self.client.post_all_pages(
                        self.config.services.approved_meter_url,
                        build_approved_meter_payload(
                            meter_ids,
                            period=period_timestamp(store.period),
                            meter_reading_company_id=task.meter_reading_company_id,
                            page_size=self.config.etl.approved_meter_page_size,
                            id_parameter=id_parameter,
                            last_version=last_version,
                        ),
                        page_size=self.config.etl.approved_meter_page_size,
                    )
                finally:
                    delay = self.config.etl.approved_meter_request_sleep_seconds
                    if delay > 0:
                        time.sleep(delay)

            def prepare_row(raw_row: dict[str, Any]) -> dict[str, Any]:
                raw_effective_date = raw_row.get("effectiveDate")
                if raw_effective_date is None or not str(raw_effective_date).strip():
                    raise ValueError(
                        "Onaylı sayaç servisi yanıtında effectiveDate eksik/boş: "
                        f"meterId={raw_row.get(self.config.columns.approved_meter_id)}, "
                        f"kaynak_istek_dönemi={period_timestamp(store.period)}. "
                        "İstek dönemi yanıt effectiveDate alanının yerine geçirilmedi."
                    )
                row = enrich_approved_meter_record(raw_row)
                row_source = row.get(self.config.columns.approved_meter_id, task.key)
                row.setdefault("_lum_source_id", str(row_source))
                row.setdefault("_lum_request_period", period_timestamp(store.period))
                row.setdefault(
                    "_lum_request_meter_reading_company_id",
                    task.meter_reading_company_id,
                )
                return row

            return fetch_approved_meter_task(
                task,
                request=lambda ids: request_ids(ids, last_version=True),
                request_without_last_version=lambda ids: request_ids(ids, last_version=None),
                prepare=prepare_row,
                meter_column=self.config.columns.approved_meter_id,
                cancellation=cancellation,
            )

        buffered_rows: list[dict[str, Any]] = []
        buffered_errors: list[dict[str, Any]] = []
        buffered_outcomes: list[dict[str, Any]] = []
        completed_count = 0
        fallback_count = 0
        last_version_fallback_count = 0

        # v0.1.44: background writer (local Parquet + copy) keeps requests flowing.
        writer = CheckpointWriter(store, staging_dir=staging_dir_for(self.config),
                                  queue_limit=self.config.etl.hourly_write_queue_size,
                                  name='lum-meter-writer')

        def flush() -> None:
            nonlocal buffered_rows, buffered_errors, buffered_outcomes
            if not buffered_outcomes:
                return
            datasets = {"approved_meter": buffered_rows}
            if buffered_errors:
                datasets["errors"] = buffered_errors
            writer.submit(
                datasets,
                buffered_outcomes,
                f"{completed_count:08d}-{uuid.uuid4().hex[:8]}",
            )
            buffered_rows = []
            buffered_errors = []
            buffered_outcomes = []

        if progress:
            progress(
                0,
                total,
                f"{len(tasks):,} toplam request, {len(rejects):,} elenen EIC; "
                f"{total:,} request çalışacak.",
            )
        scheduler_kwargs = {
            'max_workers': self.config.etl.approved_meter_max_workers,
            'pending_factor': self.config.etl.approved_meter_pending_factor,
        }
        if cancellation is not None:
            scheduler_kwargs['cancellation'] = cancellation
        if progress is not None and isinstance(self.client, ApiClient):
            scheduler_kwargs['on_idle'] = lambda: progress(
                completed_count, total,
                f"EPYS yanıtı bekleniyor; {completed_count:,}/{total:,} istek tamamlandı. "
                f"{self.config.etl.approved_meter_max_workers} işçi çalışıyor. "
                "Ağ timeout/tekrarları zaman alabilir.",
            )
        with writer:
            for _task, future in bounded_parallel_map(fetch, pending, **scheduler_kwargs):
                try:
                    result = future.result()
                except CancellationRequested:
                    continue
                buffered_rows.extend(result.rows)
                buffered_outcomes.extend(result.outcomes)
                buffered_errors.extend(result.errors)
                fallback_count += result.fallback_count
                last_version_fallback_count += result.last_version_fallback_count
                completed_count += 1
                if progress and (completed_count == total or completed_count % progress_every == 0):
                    progress(
                        completed_count, total,
                        f"{completed_count:,}/{total:,} request tamamlandı; "
                        f"{fallback_count:,} tekli kurtarma sorgusu; "
                        f"{last_version_fallback_count:,} isLastVersion=null denemesi."
                    )
                if completed_count % self.config.etl.approved_meter_checkpoint_every == 0:
                    flush()
            flush()
        if progress and writer.stats['batches']:
            progress(completed_count, total, writer.describe())

    def _normalize_run(
        self,
        store: RunStore,
        progress: ProgressCallback | None,
        cancellation: CancellationToken | None = None,
    ) -> None:
        """meterId gruplarını hash-partition ederek RAM kullanımını sınırlar."""

        entries = store.manifest.get("datasets", {}).get("approved_meter", {}).get("files", [])
        raw_files = [self.layout.root / str(path) for path in entries]
        if not raw_files:
            return
        raw_source = self.query_engine.parquet_source(raw_files)
        columns = {column.name for column in self.query_engine.columns(raw_source)}
        meter_column = self.config.columns.approved_meter_id
        if meter_column not in columns:
            raise ConfigurationError(
                f"Sayaç normalizasyonu için '{meter_column}' sütunu bulunamadı."
            )
        partition_count = max(1, self.config.etl.approved_meter_normalization_partitions)
        fingerprint = source_fingerprint(entries)
        generation_info = store.manifest.get('derived_generations', {}).get('approved_meter_normalized', {})
        if (generation_info.get('generation') and
                generation_info.get('source_fingerprint') == fingerprint and
                store.manifest.get('datasets', {}).get('approved_meter_normalized', {}).get('files')):
            self._resolve_normalization_errors(store)
            return
        pending_partitions = list(range(partition_count))
        if cancellation is not None:
            cancellation.raise_if_requested()

        # Source Parquet is scanned once. Unlike the former .df() approach,
        # only one meter-hash partition at a time is materialized in pandas.
        # Temp files remain local and are cleaned on normal completion/error.
        if progress:
            progress(0, partition_count,
                     "Sayaç normalizasyonu hazırlanıyor; ham veri ortak alandan bir kez okunuyor. "
                     "Yerel diskte parçalara ayrılıyor (belleğe tamamı alınmıyor).")
        local_stage = self.config.local_cache / 'approved_meter_staging'
        local_stage.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='lum-meter-', dir=local_stage) as temporary:
            source_partitions = Path(temporary) / 'raw_partitions'
            try:
                with self.query_engine.connect() as connection:
                    stage_meter_partitions(
                        connection, raw_source, meter_column,
                        partition_count, source_partitions,
                    )
                verify_staged_partitions(source_partitions, partition_count)
            except Exception as exc:
                source_key = 'normalization-input'
                store.commit_batch({
                    'errors': [{
                        '_lum_source_id': source_key,
                        'request_name': 'approved_meter_normalization_input',
                        'error': str(exc), 'traceback': traceback.format_exc(),
                    }]
                }, [{
                    'dataset': 'normalization_errors', 'source_id': source_key,
                    'status': 'error', 'error': str(exc),
                }], batch_name=f'normalized-input-error-{uuid.uuid4().hex[:8]}')
                return

            generation = uuid.uuid4().hex
            staged_batches: list[dict[str, Any]] = []
            for completed_partition_count, partition in enumerate(pending_partitions, start=1):
                if cancellation is not None:
                    cancellation.raise_if_requested()
                source_key = f'partition={partition:04d}/{partition_count:04d}'
                try:
                    files_for_partition = partition_files(source_partitions, partition)
                    rows: list[dict[str, Any]] = []
                    if files_for_partition:
                        local_source = self.query_engine.parquet_source(files_for_partition)
                        with self.query_engine.connect() as connection:
                            partition_frame = connection.execute(
                                f'SELECT * FROM ({local_source}) AS local_part'
                            ).df()
                        normalized = normalize_approved_meter_frame(partition_frame)
                        normalized = normalized.astype(object).where(pd.notna(normalized), None)
                        rows = normalized.to_dict(orient='records')
                        del partition_frame, normalized
                    published_files: list[dict[str, Any]] = []
                    if rows:
                        target = normalized_partition_target(store.run_dir, generation, partition)
                        count = write_parquet_atomic(target, rows, metadata={
                            '_lum_run_id': store.run_id, '_lum_extracted_at': store.extracted_at,
                            '_lum_period': store.period, '_lum_dataset': 'approved_meter_normalized',
                        })
                        published_files.append({
                            'path': store._relative(target), 'rows': count,
                            'columns': parquet_columns(target),
                        })
                    staged_batches.append({
                        'files': published_files,
                        'outcomes': [{
                            'dataset': 'approved_meter_normalized', 'source_id': source_key,
                            'status': 'success' if rows else 'empty', 'row_count': len(rows),
                        }],
                    })
                except CancellationRequested:
                    raise
                except Exception as exc:
                    store.commit_batch({'errors': [{
                        '_lum_source_id': source_key,
                        'request_name': 'approved_meter_normalization',
                        'error': str(exc), 'traceback': traceback.format_exc(),
                    }]}, [{'dataset': 'normalization_errors', 'source_id': source_key,
                            'status': 'error', 'error': str(exc)}],
                            batch_name=f'normalized-error-{uuid.uuid4().hex[:8]}')
                    return  # A partially built generation must never be published.
                if progress:
                    progress(completed_partition_count, partition_count,
                             f'Sayaç normalizasyonu {completed_partition_count}/{partition_count}')
            if cancellation is not None:
                cancellation.raise_if_requested()
            store.publish_derived_generation(
                'approved_meter_normalized', generation, staged_batches,
                source_fingerprint=fingerprint,
            )
            # A previous failed attempt may have left a normalization_errors
            # outcome on this Run ID. Clear it only AFTER successful publication;
            # never erase failure evidence when derived files are incomplete.
            self._resolve_normalization_errors(store)

    @staticmethod
    def _resolve_normalization_errors(store: RunStore) -> None:
        generation = (store.manifest.get('derived_generations', {})
                      .get('approved_meter_normalized', {}).get('generation'))
        if not generation or not store.manifest.get('datasets', {}).get('approved_meter_normalized', {}).get('files'):
            return
        recovered = [
            {
                'dataset': 'normalization_errors', 'source_id': source_id,
                'status': 'success', 'row_count': 0,
                'resolved_by_generation': generation,
            }
            for (dataset, source_id), outcome in store._latest_outcomes.items()
            if dataset == 'normalization_errors' and outcome.get('status') == 'error'
        ]
        if recovered:
            store.commit_batch({}, recovered, batch_name=f'normalized-recovered-{uuid.uuid4().hex[:8]}')
