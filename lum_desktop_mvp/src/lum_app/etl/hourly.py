from __future__ import annotations

import os
import tempfile
import traceback
import uuid
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

from lum_app.api.client import ApiClient
from lum_app.atomic import FileLock
from lum_app.config import AppConfig
from lum_app.etl.helpers import waiting_text
from lum_app.etl.outcomes import classify_error, error_kind, is_throttling_error, is_timeout_error
from lum_app.etl.concurrency import AdaptiveConcurrency, bounded_parallel_map
from lum_app.etl.cancellation import CancellationToken, CancellationRequested
from lum_app.etl.helpers import distinct_values
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout, normalize_period
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.run_use import run_read_lease

ProgressCallback = Callable[[int, int, str], None]


class HourlyDetailPipeline:
    GROUP = "hourly_detail"
    VALID_DATASETS = ("production", "consumption", "irregularity")

    def _write_queue_size(self) -> int:
        return max(1, self.config.etl.hourly_write_queue_size)

    def _pending_factor(self) -> int:
        return max(1, self.config.etl.hourly_pending_factor)

    def __init__(self, config: AppConfig, layout: RootLayout, client: ApiClient) -> None:
        self.config = config
        self.layout = layout
        self.client = client
        self.catalog = RunCatalog(layout)

    def _adaptive_limiter(self) -> AdaptiveConcurrency | None:
        """Screen 4 only: EPYS latency-bound, so parallelism seeks throughput."""
        if self.GROUP != "hourly_detail":
            return None
        ceiling = int(self.config.etl.hourly_adaptive_max_workers or 0)
        start = max(1, int(self.config.etl.hourly_max_workers))
        if ceiling <= start:
            return None
        return AdaptiveConcurrency(start, minimum=min(4, start), maximum=ceiling)

    def _fetch_rows(self, dataset, source_id):
        parameter = self.config.services.hourly_parameter_for(dataset)
        return self.client.post_all_pages(
            self.config.services.hourly_url_for(dataset),
            {parameter: source_id, "page": {"number": 1, "size": self.config.etl.hourly_page_size}},
            page_size=self.config.etl.hourly_page_size,
        )

    def _source_ids(self, period: str, dataset: str) -> list[Any]:
        source_id = getattr(self, '_pinned_run_ids', {}).get(dataset)
        summary_run = (self.catalog.get(source_id) if source_id
                       else self.catalog.latest('monthly_summary', period))
        if summary_run.group != 'monthly_summary' or summary_run.period != period or summary_run.status not in {'success','partial'}:
            raise ValueError('Kaynak ozet cekimi artik uygun degil')
        with run_read_lease(self.layout, (summary_run.run_id,)):
            files = self.catalog.files(summary_run, dataset)
            detail_column = self.config.columns.detail_id_for(dataset)
            return distinct_values(files, detail_column)

    def run(
        self,
        period: str,
        *,
        datasets: Iterable[str] = ("production", "consumption"),
        refresh_mode: str = "missing",
        resume_run_id: str | None = None,
        progress: ProgressCallback | None = None,
        cancellation: CancellationToken | None = None,
    ) -> dict[str, Any]:
        period = normalize_period(period)
        selected = tuple(dict.fromkeys(datasets))
        unknown = set(selected) - set(self.VALID_DATASETS)
        if unknown:
            raise ValueError(f"Bilinmeyen saatlik veri türleri: {', '.join(sorted(unknown))}")
        if "irregularity" in selected and not self.config.services.hourly_irregularity_enabled:
            raise ValueError("Saatlik usulsüzlük servisi config.toml içinde etkin değil.")
        if refresh_mode not in {"missing", "full"}:
            raise ValueError("refresh_mode yalnız 'missing' veya 'full' olabilir.")
        url_fields = {
            "production": "hourly_production_url",
            "consumption": "hourly_consumption_url",
            "irregularity": "hourly_irregularity_url",
        }
        if self.GROUP == "hourly_detail":
            self.config.require_urls(*(url_fields[item] for item in selected))
        else:
            self.config.require_urls(self.SERVICE_URL_FIELD)

        lock_path = self.layout.locks / f"{self.GROUP}_{period}.lock"
        with FileLock(lock_path, timedelta(hours=self.config.etl.lock_stale_hours)):
            if cancellation is not None and isinstance(self.client, ApiClient):
                self.client._cancellation = cancellation
            source_group = ('monthly_summary' if self.GROUP == 'hourly_detail'
                            else 'approved_meter')
            if resume_run_id:
                previous = self.catalog.get(resume_run_id)
                if previous.group != self.GROUP or previous.period != period:
                    raise ValueError('Saatlik devam cekiminin grubu/donemi uyusmuyor')
                from lum_app.atomic import read_json
                original_params = read_json(previous.manifest_path).get('parameters', {})
                pins = original_params.get('source_run_ids')
                if not isinstance(pins, dict) or set(pins) != set(selected):
                    raise ValueError('Eski cekimin kaynak Run ID bilgisi eksik; otomatik devam guvenli degil')
            else:
                source_run = self.catalog.latest(source_group, period)
                pins = {dataset: source_run.run_id for dataset in selected}
            for source_id in pins.values():
                source_info = self.catalog.get(source_id)
                if (source_info.group != source_group or source_info.period != period or
                    source_info.status not in {'success','partial'}):
                    raise ValueError(f'Devam icin sabitlenen kaynak uygun degil: {source_id}')
            self._pinned_run_ids = dict(pins)
            params = {'pipeline': self.GROUP, 'datasets': list(selected),
                      'refresh_mode': refresh_mode, 'source_run_ids': dict(pins)}
            store = RunStore(self.layout, self.GROUP, period, parameters=params,
                             run_id=resume_run_id)
            if resume_run_id:
                store.begin_resume(expected_group=self.GROUP, expected_period=period,
                                   expected_parameters=params)
            try:
                return self._run(store, selected, refresh_mode, progress, cancellation)
            except CancellationRequested:
                return store.finish(stop_requested_at=cancellation.requested_at if cancellation else None)
            except Exception as exc:
                store.finish(fatal_error=str(exc))
                raise

    def _run(
        self,
        store: RunStore,
        selected: tuple[str, ...],
        refresh_mode: str,
        progress: ProgressCallback | None,
        cancellation: CancellationToken | None = None,
    ) -> dict[str, Any]:
        if cancellation is not None:
            cancellation.raise_if_requested()
        ids_by_dataset = {dataset: self._source_ids(store.period, dataset) for dataset in selected}
        current_completed = store.completed_keys()
        historical_completed: dict[str, set[str]] = {}
        if refresh_mode == "missing":
            historical_completed = {
                dataset: self.catalog.completed_source_ids(self.GROUP, store.period, dataset)
                for dataset in selected
            }

        def tasks() -> Iterable[tuple[str, Any]]:
            for dataset in selected:
                seen: set[str] = set()
                for source_id in ids_by_dataset[dataset]:
                    source_key = str(source_id)
                    if source_key in seen:
                        continue
                    seen.add(source_key)
                    if (dataset, source_key) in current_completed:
                        continue
                    if source_key in historical_completed.get(dataset, set()):
                        continue
                    yield dataset, source_id

        pending = list(tasks())
        total = len(pending)
        progress_every = max(1, total // 200) if total else 1
        if progress:
            detail = ", ".join(
                f"{dataset}: {len(values):,} ID" for dataset, values in ids_by_dataset.items()
            )
            progress(0, total, detail)

        not_found_codes = tuple(self.config.etl.not_found_error_codes)

        short_timeout = int(self.config.etl.hourly_read_timeout_seconds or 0) or None
        if short_timeout is not None and short_timeout >= self.config.http.read_timeout_seconds:
            short_timeout = None
        timeout_scope = getattr(self.client, 'read_timeout', None)

        def fetch(task: tuple[str, Any], final: bool = False) -> dict[str, Any]:
            dataset, source_id = task
            source_key = str(source_id)
            request_started = perf_counter()
            try:
                if cancellation is not None:
                    cancellation.raise_if_requested()
                if short_timeout is not None and not final and timeout_scope is not None:
                    with timeout_scope(short_timeout):
                        rows = self._fetch_rows(dataset, source_id)
                else:
                    rows = self._fetch_rows(dataset, source_id)
                for row in rows:
                    row.setdefault("_lum_source_id", source_key)
                    row.setdefault("_lum_parent_detail_id", source_id)
                return {
                    "dataset": dataset,
                    "rows": rows,
                    "outcome": {
                        "dataset": dataset,
                        "source_id": source_key,
                        "status": "success" if rows else "empty",
                        "row_count": len(rows),
                        "seconds": round(perf_counter() - request_started, 3),
                    },
                    "error": None,
                    "seconds": perf_counter() - request_started,
                    "throttled": False,
                }
            except CancellationRequested:
                raise
            except Exception as exc:
                message = str(exc)
                if (not final and short_timeout is not None and timeout_scope is not None
                        and is_timeout_error(message)):
                    return {"deferred": True, "seconds": perf_counter() - request_started}
                status = classify_error(message, not_found_codes)
                return {
                    "dataset": dataset,
                    "rows": [],
                    "outcome": {
                        "dataset": dataset,
                        "source_id": source_key,
                        "status": status,
                        "error": message,
                        "seconds": round(perf_counter() - request_started, 3),
                    },
                    "error": {
                        "_lum_source_id": source_key,
                        "request_name": f"hourly_{dataset}",
                        "error_kind": error_kind(status),
                        "error": message,
                        "traceback": traceback.format_exc(),
                    },
                    "seconds": perf_counter() - request_started,
                    "throttled": is_throttling_error(message),
                }

        buffered: dict[str, list[dict[str, Any]]] = {}
        buffered_errors: list[dict[str, Any]] = []
        buffered_outcomes: list[dict[str, Any]] = []
        completed_count = 0
        completed_rows = 0
        outcomes_count = {"success": 0, "empty": 0, "error": 0, "not_found": 0}
        started_at = perf_counter()
        write_futures: deque[Future[dict[str, Any]]] = deque()
        queue_limit = self._write_queue_size()
        write_wait_seconds = 0.0
        write_seconds = 0.0
        parquet_seconds = 0.0
        copy_seconds = 0.0
        manifest_seconds = 0.0
        written_rows = 0
        staging_dir = None
        if self.config.etl.hourly_local_staging:
            staging_dir = Path(self.config.etl.hourly_staging_dir or str(
                Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "LUM" / "staging"
            ))
            if progress:
                progress(0, total, f"Yerel Parquet hazırlama: {staging_dir}")

        def write_checkpoint(
            datasets_to_write: dict[str, list[dict[str, Any]]],
            outcomes_to_write: list[dict[str, Any]],
            batch_name: str,
        ) -> dict[str, Any]:
            write_started = perf_counter()
            timings: dict[str, float] = {}
            store.commit_batch(
                datasets_to_write,
                outcomes_to_write,
                batch_name=batch_name,
                staging_dir=staging_dir,
                timings=timings,
            )
            return {
                "batch_name": batch_name,
                "seconds": perf_counter() - write_started,
                "rows": sum(len(rows) for rows in datasets_to_write.values()),
                "timings": timings,
            }

        def retire_one() -> None:
            nonlocal write_seconds, parquet_seconds, copy_seconds, manifest_seconds, written_rows
            result = write_futures.popleft().result()
            write_seconds += result["seconds"]
            written_rows += result["rows"]
            parquet_seconds += result["timings"].get("parquet_seconds", 0.0)
            copy_seconds += result["timings"].get("copy_seconds", 0.0)
            manifest_seconds += result["timings"].get("manifest_seconds", 0.0)

        def retire_finished() -> None:
            while write_futures and write_futures[0].done():
                retire_one()

        def flush(writer: ThreadPoolExecutor) -> None:
            nonlocal buffered, buffered_errors, buffered_outcomes, write_wait_seconds
            if not buffered_outcomes:
                return
            retire_finished()
            # Doluyken yeni bir Parquet batch'ini kuyrukta tutma. Böylece
            # bekleyen büyük Python satır listeleri ayarlanan sınırı aşmaz.
            while len(write_futures) >= queue_limit:
                wait_started = perf_counter()
                retire_one()
                write_wait_seconds += perf_counter() - wait_started
            datasets_to_write = dict(buffered)
            if buffered_errors:
                datasets_to_write["errors"] = buffered_errors
            outcomes_to_write = buffered_outcomes
            batch_name = f"{completed_count:08d}-{uuid.uuid4().hex[:8]}"
            write_futures.append(
                writer.submit(
                    write_checkpoint,
                    datasets_to_write,
                    outcomes_to_write,
                    batch_name,
                )
            )
            buffered = {}
            buffered_errors = []
            buffered_outcomes = []

        # Parquet/manifest yazımı tek bir arka plan yazıcısında sıralı kalır.
        # Ana ETL thread'i bir checkpoint ortak diske yazılırken tamamlanan HTTP
        # sonuçlarını tüketmeye devam eder. Kuyruk sınırı RAM kullanımını kontrol eder.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="lum-hourly-writer") as writer:
            scheduler_kwargs = {'max_workers': self.config.etl.hourly_max_workers,
                                'pending_factor': self._pending_factor()}
            if cancellation is not None:
                scheduler_kwargs['cancellation'] = cancellation
            limiter = self._adaptive_limiter()
            if limiter is not None:
                scheduler_kwargs['limiter'] = limiter
                if progress:
                    progress(0, total, f"Uyarlamalı paralellik: {limiter.initial} ile başlıyor, "
                                       f"iş hacmi arttıkça en fazla {limiter.maximum}.")
            if progress is not None:
                scheduler_kwargs['on_idle'] = lambda: progress(
                    completed_count, total, waiting_text(completed_count, total, started_at)
                    + (f" ({limiter.describe()})" if limiter is not None else ""))
            deferred: list[tuple[str, Any]] = []

            def handle(task, future) -> None:
                nonlocal completed_count, completed_rows
                try:
                    result = future.result()
                except CancellationRequested:
                    return
                if result.get("deferred"):
                    deferred.append(task)
                    if limiter is not None:
                        limiter.record(result.get("seconds", 0.0))
                    return
                result_rows = result["rows"]
                buffered.setdefault(result["dataset"], []).extend(result_rows)
                buffered_outcomes.append(result["outcome"])
                if result["error"]:
                    buffered_errors.append(result["error"])
                completed_count += 1
                outcomes_count[result["outcome"]["status"]] += 1
                if limiter is not None:
                    limiter.record(result.get("seconds", 0.0),
                                   throttled=bool(result.get("throttled")))
                if (progress and result["error"] and result["outcome"]["status"] == "error"
                        and outcomes_count["error"] <= 3):
                    progress(completed_count, total, f"İstek hatası: {result['error']['error']}")
                completed_rows += len(result_rows)
                retire_finished()
                if progress and (
                    completed_count == total or completed_count % progress_every == 0
                ):
                    elapsed = max(0.001, perf_counter() - started_at)
                    rate = completed_count / elapsed
                    progress(
                        completed_count,
                        total,
                        f"{completed_count:,}/{total:,} detay ID; "
                        f"{completed_rows:,} satır; {rate:.2f} ID/sn; "
                        f"verili: {outcomes_count['success']}; boş: {outcomes_count['empty']}; "
                        f"veri yok (EPYS): {outcomes_count['not_found']}; "
                        f"hatalı: {outcomes_count['error']}; "
                        + (f"{limiter.describe()}; " if limiter is not None else "")
                        + f"yazma kuyruğu: {len(write_futures)}/{queue_limit}; "
                        f"yazıcı bekleme: {write_wait_seconds:.1f} sn",
                    )
                if completed_count % self.config.etl.hourly_checkpoint_every == 0:
                    flush(writer)
            for task, future in bounded_parallel_map(fetch, pending, **scheduler_kwargs):
                handle(task, future)
            if deferred and not (cancellation is not None and cancellation.requested):
                if progress:
                    progress(completed_count, total,
                             f"{len(deferred):,} istek {short_timeout} sn içinde yanıt vermedi; "
                             "normal zaman aşımıyla yeniden deneniyor.")
                retry_kwargs = {'max_workers': max(1, min(self.config.etl.hourly_max_workers,
                                                          len(deferred))),
                                'pending_factor': 1}
                if cancellation is not None:
                    retry_kwargs['cancellation'] = cancellation
                for task, future in bounded_parallel_map(
                        lambda item: fetch(item, final=True), deferred, **retry_kwargs):
                    handle(task, future)
            flush(writer)
            if progress:
                text = ('Durdurma istendi; yazma kuyrugu bosaltiliyor.' if cancellation is not None and cancellation.requested
                        else 'İstekler bitti; ortak alana aktarım tamamlanıyor.')
                progress(completed_count, total, text)
            while write_futures:
                retire_one()
            if progress and written_rows:
                progress(
                    completed_count, total,
                    f"Yazıcı: {written_rows:,} satır; toplam {write_seconds:.1f} sn "
                    f"(yerel Parquet {parquet_seconds:.1f}, ortak alana kopya "
                    f"{copy_seconds:.1f}, manifest {manifest_seconds:.1f}); "
                    f"kuyruk bekleme {write_wait_seconds:.1f} sn.",
                )
            if progress and limiter is not None:
                progress(completed_count, total,
                         f"Paralellik: en yüksek {limiter.peak_limit}, son {limiter.describe()}.")
            if limiter is not None:
                store.manifest.setdefault('parameters', {})
                store.manifest['adaptive_concurrency'] = {
                    'initial': limiter.initial, 'maximum': limiter.maximum,
                    'peak': limiter.peak_limit, 'final': limiter.limit,
                    'changes': limiter.changes,
                    'last_latency_seconds': limiter.last_latency,
                    'last_throughput': limiter.last_throughput,
                }
        return store.finish(stop_requested_at=(cancellation.requested_at if cancellation and cancellation.requested else None))
