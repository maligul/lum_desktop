from __future__ import annotations

from time import perf_counter

import traceback
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any, ClassVar

from lum_app.api.client import ApiClient
from lum_app.atomic import FileLock
from lum_app.config import AppConfig
from lum_app.etl.checkpoint_writer import CheckpointWriter, staging_dir_for
from lum_app.etl.helpers import waiting_text
from lum_app.etl.outcomes import classify_error, error_kind
from lum_app.etl.concurrency import bounded_parallel_map
from lum_app.etl.cancellation import CancellationToken, CancellationRequested
from lum_app.etl.helpers import distinct_values, meter_id_from_eic
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout, normalize_period, period_timestamp

ProgressCallback = Callable[[int, int, str], None]


class MonthlySummaryPipeline:
    DATASET_URL_FIELDS: ClassVar[dict[str, str]] = {
        "production": "monthly_production_url",
        "consumption": "monthly_consumption_url",
        "irregularity": "monthly_irregularity_url",
    }

    def __init__(
        self,
        config: AppConfig,
        layout: RootLayout,
        client: ApiClient,
    ) -> None:
        self.config = config
        self.layout = layout
        self.client = client

    def run(
        self,
        period: str,
        *,
        resume_run_id: str | None = None,
        progress: ProgressCallback | None = None,
        cancellation: CancellationToken | None = None,
    ) -> dict[str, Any]:
        period = normalize_period(period)
        self.config.require_urls(
            "all_tax_no_url",
            "monthly_production_url",
            "monthly_consumption_url",
            "monthly_irregularity_url",
        )
        lock_path = self.layout.locks / f"monthly_summary_{period}.lock"
        stale_after = timedelta(hours=self.config.etl.lock_stale_hours)
        with FileLock(lock_path, stale_after):
            if cancellation is not None and isinstance(self.client, ApiClient):
                self.client._cancellation = cancellation
            params = {'pipeline': 'monthly_summary'}
            store = RunStore(
                self.layout,
                "monthly_summary",
                period,
                parameters=params,
                run_id=resume_run_id,
            )
            if resume_run_id is not None:
                store.begin_resume(expected_group='monthly_summary', expected_period=period,
                                   expected_parameters=params)
            try:
                return self._run(store, progress, cancellation)
            except CancellationRequested:
                return store.finish(stop_requested_at=cancellation.requested_at if cancellation else None)
            except Exception as exc:
                store.finish(fatal_error=str(exc))
                raise

    def _tax_groups(self, store: RunStore, progress=None,
                    cancellation: CancellationToken | None = None) -> list[dict[str, Any]]:
        completed = store.completed_keys()
        if ("tax_groups", "__period__") in completed:
            files = [
                self.layout.root / item
                for item in store.manifest.get("datasets", {})
                .get("tax_groups", {})
                .get("files", [])
            ]
            facility_ids = distinct_values(files, self.config.columns.facility_group_detail_id)
            return [{self.config.columns.facility_group_detail_id: value} for value in facility_ids]

        payload = {
            "period": period_timestamp(store.period),
            "meterReadingCompany": None,
            "taxNo": None,
            "groupNo": None,
            "groupStatus": None,
            "page": {"number": 1, "size": self.config.etl.tax_groups_page_size},
        }
        rows = []
        if progress:
            progress(0, 0, f"VKN/grup listesi: sayfa boyutu {self.config.etl.tax_groups_page_size}")
        if cancellation is not None:
            cancellation.raise_if_requested()
        for number, items, total in self.client.iter_pages(
            self.config.services.all_tax_no_url, payload,
            page_size=self.config.etl.tax_groups_page_size,
        ):
            if cancellation is not None:
                cancellation.raise_if_requested()
            rows.extend(items)
            if progress:
                progress(number, total or 0, f"VKN/grup sayfa {number}: {len(rows):,} kayıt alındı")
        facility_column = self.config.columns.facility_group_detail_id
        if cancellation is not None:
            cancellation.raise_if_requested()
        for row in rows:
            source_id = row.get(facility_column)
            row.setdefault("_lum_source_id", "" if source_id is None else str(source_id))
        store.commit_batch(
            {"tax_groups": rows},
            [
                {
                    "dataset": "tax_groups",
                    "source_id": "__period__",
                    "status": "success" if rows else "empty",
                    "row_count": len(rows),
                }
            ],
            batch_name="000000-tax-groups",
            staging_dir=staging_dir_for(self.config),
        )
        return rows

    def _run(
        self,
        store: RunStore,
        progress: ProgressCallback | None,
        cancellation: CancellationToken | None = None,
    ) -> dict[str, Any]:
        tax_groups = self._tax_groups(store, progress, cancellation)
        facility_column = self.config.columns.facility_group_detail_id
        facility_ids = list(
            dict.fromkeys(
                row.get(facility_column)
                for row in tax_groups
                if row.get(facility_column) is not None
            )
        )
        completed_keys = store.completed_keys()
        endpoint_items = tuple(
            (dataset, getattr(self.config.services, url_field))
            for dataset, url_field in self.DATASET_URL_FIELDS.items()
        )

        def needs_work(facility_id: Any) -> bool:
            key = str(facility_id)
            return any((dataset, key) not in completed_keys for dataset, _ in endpoint_items)

        pending_ids = [value for value in facility_ids if needs_work(value)]
        total = len(pending_ids)
        progress_every = max(1, total // 200) if total else 1
        if progress:
            progress(0, total, f"{len(facility_ids):,} facilityGroupDetailId bulundu.")

        def fetch_one(facility_id: Any) -> dict[str, Any]:
            source_key = str(facility_id)
            datasets: dict[str, list[dict[str, Any]]] = {}
            outcomes: list[dict[str, Any]] = []
            errors: list[dict[str, Any]] = []
            for dataset, url in endpoint_items:
                if cancellation is not None and cancellation.requested:
                    break
                if (dataset, source_key) in completed_keys:
                    continue
                try:
                    rows = self.client.post_all_pages(
                        url,
                        {
                            "facilityGroupDetailId": facility_id,
                            "page": {"number": 1, "size": self.config.etl.facility_page_size},
                        },
                        page_size=self.config.etl.facility_page_size,
                    )
                    eic_column = {
                        "production": self.config.columns.production_eic,
                        "consumption": self.config.columns.consumption_eic,
                    }.get(dataset)
                    for row in rows:
                        row.setdefault("_lum_source_id", source_key)
                        row.setdefault("_lum_facility_group_detail_id", facility_id)
                        existing_meter_id = row.get(self.config.columns.summary_meter_id)
                        if eic_column and existing_meter_id in (None, "", "nan", "<NA>"):
                            meter_id = meter_id_from_eic(row.get(eic_column))
                            if meter_id is not None:
                                row[self.config.columns.summary_meter_id] = meter_id
                    datasets[dataset] = rows
                    outcomes.append(
                        {
                            "dataset": dataset,
                            "source_id": source_key,
                            "status": "success" if rows else "empty",
                            "row_count": len(rows),
                        }
                    )
                except CancellationRequested:
                    # Incomplete pagination is never reported as empty/error.
                    break
                except Exception as exc:
                    # v0.1.45: EPYS "grup verisi bulunamadı" (LUY-154) etc. -> veri yok
                    status = classify_error(str(exc), self.config.etl.not_found_error_codes)
                    error = {
                        "_lum_source_id": source_key,
                        "facilityGroupDetailId": facility_id,
                        "request_name": dataset,
                        "error_kind": error_kind(status),
                        "error": str(exc),
                        "traceback": traceback.format_exc(),
                    }
                    errors.append(error)
                    outcomes.append(
                        {
                            "dataset": dataset,
                            "source_id": source_key,
                            "status": status,
                            "error": str(exc),
                        }
                    )
            if errors:
                datasets["errors"] = errors
            return {"datasets": datasets, "outcomes": outcomes}

        buffered_datasets: dict[str, list[dict[str, Any]]] = {}
        buffered_outcomes: list[dict[str, Any]] = []
        buffered_facilities = 0
        completed_count = 0

        # v0.1.44: checkpoints are written by a background thread (local
        # Parquet first, then a copy to the share) so requests keep flowing.
        writer = CheckpointWriter(store, staging_dir=staging_dir_for(self.config),
                                  queue_limit=self.config.etl.hourly_write_queue_size,
                                  name='lum-monthly-writer')

        def flush() -> None:
            nonlocal buffered_datasets, buffered_outcomes, buffered_facilities
            if not buffered_outcomes:
                return
            writer.submit(
                buffered_datasets,
                buffered_outcomes,
                f"{completed_count:08d}-{uuid.uuid4().hex[:8]}",
            )
            buffered_datasets = {}
            buffered_outcomes = []
            buffered_facilities = 0

        scheduler_kwargs: dict[str, Any] = {'max_workers': self.config.etl.max_workers}
        if cancellation is not None:
            scheduler_kwargs['cancellation'] = cancellation
        idle_started = perf_counter()
        if progress is not None:
            scheduler_kwargs['on_idle'] = lambda: progress(
                completed_count, total, waiting_text(completed_count, total, idle_started))
        with writer:
            for facility_id, future in bounded_parallel_map(
                fetch_one, pending_ids, **scheduler_kwargs,
            ):
                try:
                    bundle = future.result()
                except CancellationRequested:
                    continue
                except Exception as exc:
                    source_key = str(facility_id)
                    bundle = {
                        "datasets": {
                            "errors": [
                                {
                                    "_lum_source_id": source_key,
                                    "facilityGroupDetailId": facility_id,
                                    "request_name": "GENERAL",
                                    "error": str(exc),
                                    "traceback": traceback.format_exc(),
                                }
                            ]
                        },
                        "outcomes": [
                            {
                                "dataset": dataset,
                                "source_id": source_key,
                                "status": "error",
                                "error": str(exc),
                            }
                            for dataset, _ in endpoint_items
                            if (dataset, source_key) not in completed_keys
                        ],
                    }
                for dataset, rows in bundle["datasets"].items():
                    buffered_datasets.setdefault(dataset, []).extend(rows)
                buffered_outcomes.extend(bundle["outcomes"])
                buffered_facilities += 1
                completed_count += 1
                if progress and (completed_count == total or completed_count % progress_every == 0):
                    progress(completed_count, total, f"{completed_count:,}/{total:,} tesis işlendi.")
                if buffered_facilities >= self.config.etl.monthly_checkpoint_every:
                    flush()
            flush()
        if progress and writer.stats['batches']:
            progress(completed_count, total, writer.describe())
        return store.finish(stop_requested_at=(cancellation.requested_at if cancellation and cancellation.requested else None))
