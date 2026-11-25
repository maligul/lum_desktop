"""Recover approved-meter batches at individual meter granularity.

Only one grouped request is made under normal conditions. A failed group,
or IDs missing from an otherwise successful group, are retried individually.
Committed per-meter outcomes let resumed runs avoid duplicate raw rows.
"""

from __future__ import annotations

import traceback
from datetime import UTC, datetime, timedelta, timezone
from math import isfinite
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any
from lum_app.etl.cancellation import CancellationToken, CancellationRequested


@dataclass(frozen=True, slots=True)
class MeterRequestTask:
    meter_reading_company_id: int
    meter_ids: tuple[int, ...]

    @property
    def key(self) -> str:
        values = ",".join(str(value) for value in self.meter_ids)
        return f"mrc={self.meter_reading_company_id}|meters={values}"

    def meter_key(self, meter_id: int) -> str:
        return f"mrc={self.meter_reading_company_id}|meter={meter_id}"


@dataclass(slots=True)
class MeterFetchResult:
    rows: list[dict[str, Any]]
    outcomes: list[dict[str, Any]]
    errors: list[dict[str, Any]]
    fallback_count: int
    last_version_fallback_count: int = 0


def _version_order(value: Any) -> tuple[str, Any]:
    """Order ISO version timestamps chronologically, not lexicographically."""
    if isinstance(value, bool) or value is None:
        raise ValueError('Boş/geçersiz version; en güncel sürüm seçilemedi')
    if isinstance(value, (int, float)):
        if not isfinite(value):
            raise ValueError('Geçersiz sayısal version')
        return ('number', value)
    text = str(value).strip()
    if not text:
        raise ValueError('Boş version; en güncel sürüm seçilemedi')
    if re.fullmatch(r'[0-9]+', text):
        return ('number', int(text))
    if re.fullmatch(r'[0-9]{4}-(?:0[1-9]|1[0-2])', text):
        text += '-01'
    try:
        timestamp = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f'Geçersiz version biçimi: {value!r}') from exc
    if timestamp.tzinfo is None:
        # EPYS periods/timestamps are Turkey-local when offset is absent.
        timestamp = timestamp.replace(tzinfo=timezone(timedelta(hours=3)))
    return ('timestamp', timestamp.astimezone(UTC))


def select_latest_meter_version(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep every record at the newest version (including partial intervals)."""
    if not rows:
        return rows
    keys = [_version_order(row.get('version')) for row in rows]
    if len({kind for kind, _value in keys}) > 1:
        raise ValueError('Karışık version türleri; en güncel sürüm belirlenemedi')
    newest = max(key for _kind, key in keys)
    return [row for row, (_kind, key) in zip(rows, keys, strict=True) if key == newest]



def build_approved_meter_payload(
    meter_ids: tuple[int, ...],
    *,
    period: str,
    meter_reading_company_id: int,
    page_size: int,
    id_parameter: str,
    last_version: bool | None,
) -> dict[str, Any]:
    """Build the EPYS request; ``None`` becomes JSON null for the fallback."""
    return {
        "page": {"number": 1, "size": page_size},
        "period": period,
        "version": None,
        "isLastVersion": last_version,
        "isRetrospective": False,
        id_parameter: list(meter_ids),
        "readStatus": True,
        "meterReadingCompany": meter_reading_company_id,
    }


def pending_meter_tasks(
    tasks: Iterable[MeterRequestTask],
    completed_keys: set[tuple[str, str]],
) -> list[MeterRequestTask]:
    """Honor legacy batch outcomes and new per-meter checkpoints on resume."""
    pending: list[MeterRequestTask] = []
    for task in tasks:
        if ("approved_meter", task.key) in completed_keys:
            continue
        remaining = tuple(
            meter_id for meter_id in task.meter_ids
            if ("approved_meter", task.meter_key(meter_id)) not in completed_keys
        )
        if remaining:
            pending.append(MeterRequestTask(task.meter_reading_company_id, remaining))
    return pending


def _meter_number(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("Sayaç ID boolean olamaz")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise ValueError(f"Servis yanıtındaki sayaç ID geçersiz: {value!r}")


def fetch_approved_meter_task(
    task: MeterRequestTask,
    *,
    request: Callable[[tuple[int, ...]], list[dict[str, Any]]],
    prepare: Callable[[dict[str, Any]], dict[str, Any]],
    meter_column: str = "meterId",
    request_without_last_version: Callable[[tuple[int, ...]], list[dict[str, Any]]] | None = None,
    cancellation: CancellationToken | None = None,
) -> MeterFetchResult:
    """Perform one batch, then retry all failed or omitted IDs as single requests.

    The caller persists rows and outcomes atomically in one RunStore batch.
    A partial outcome on the grouped task is deliberately not resumable as
    complete; successful individuals retain their own completed markers.
    """
    if cancellation is not None and cancellation.requested:
        return MeterFetchResult([], [], [], 0, 0)

    def collect(
        ids: tuple[int, ...],
        *,
        requester: Callable[[tuple[int, ...]], list[dict[str, Any]]] = request,
        newest_only: bool = False,
    ) -> dict[int, list[dict[str, Any]]]:
        if cancellation is not None:
            cancellation.raise_if_requested()
        data = requester(ids)
        buckets: dict[int, list[dict[str, Any]]] = {item: [] for item in ids}
        for row in data:
            if not isinstance(row, dict):
                raise ValueError("Servis satırı beklenen JSON nesnesi değil")
            meter_id = _meter_number(row.get(meter_column))
            if meter_id not in buckets:
                raise ValueError(f"Servis istenmeyen meterId döndürdü: {meter_id}")
            buckets[meter_id].append(row)
        return {
            item: [prepare(row) for row in
                   (select_latest_meter_version(raw_rows) if newest_only else raw_rows)]
            for item, raw_rows in buckets.items()
        }

    grouped_error: str | None = None
    fallback_count = 0
    try:
        by_meter = collect(task.meter_ids)
    except CancellationRequested:
        return MeterFetchResult([], [], [], 0, 0)
    except Exception as exc:
        by_meter = {item: [] for item in task.meter_ids}
        grouped_error = str(exc)

    missing = (
        list(task.meter_ids) if grouped_error is not None
        else [item for item in task.meter_ids if not by_meter[item]]
    )
    failures: dict[int, tuple[str, str]] = {}
    recovered_without_last_version: set[int] = set()
    last_version_attempted: set[int] = set()
    last_version_fallback_count = 0
    # A single request already failed: do not repeat the same call immediately.
    if len(task.meter_ids) == 1:
        # The initial call was already individual: never repeat the same
        # isLastVersion=True request, even if it returned an empty page.
        if grouped_error is not None:
            failures[task.meter_ids[0]] = (grouped_error, "")
        missing = []

    for meter_id in missing:
        if cancellation is not None and cancellation.requested:
            break
        fallback_count += 1
        try:
            by_meter[meter_id] = collect((meter_id,))[meter_id]
        except CancellationRequested:
            break
        except Exception as exc:
            failures[meter_id] = (str(exc), traceback.format_exc())

    # Some EPYS meter IDs return zero rows with isLastVersion=True even though
    # earlier/later versions are available. Only empty successful responses
    # qualify for this second request. Keep any genuine request failures in
    # the error manifest so they can be retried, rather than silently hide them.
    if request_without_last_version is not None:
        for meter_id in task.meter_ids:
            if cancellation is not None and cancellation.requested:
                break
            if by_meter[meter_id] or meter_id in failures:
                continue
            fallback_count += 1
            last_version_fallback_count += 1
            last_version_attempted.add(meter_id)
            try:
                recovered = collect(
                    (meter_id,), requester=request_without_last_version,
                    newest_only=True,
                )[meter_id]
                by_meter[meter_id] = recovered
                if recovered:
                    recovered_without_last_version.add(meter_id)
            except CancellationRequested:
                break
            except Exception as exc:
                failures[meter_id] = (str(exc), traceback.format_exc())

    unresolved_ids = {
        meter_id for meter_id in task.meter_ids
        if cancellation is not None and cancellation.requested
        and not by_meter[meter_id] and meter_id not in failures
    }
    if len(unresolved_ids) == len(task.meter_ids):
        return MeterFetchResult([], [], [], fallback_count, last_version_fallback_count)
    outcomes: list[dict[str, Any]] = [
        {
            "dataset": "approved_meter",
            "source_id": task.key,
            "status": "partial" if failures or unresolved_ids else "success",
            "row_count": sum(len(items) for items in by_meter.values()),
            "fallback_count": fallback_count,
            "last_version_fallback_count": last_version_fallback_count,
        }
    ]
    errors: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for meter_id in task.meter_ids:
        if meter_id in unresolved_ids:
            continue
        individual_rows = by_meter[meter_id]
        rows.extend(individual_rows)
        error = failures.get(meter_id)
        outcome = {
            "dataset": "approved_meter", "source_id": task.meter_key(meter_id),
            "status": "error" if error else ("success" if individual_rows else "empty"),
            "row_count": len(individual_rows),
        }
        if meter_id in recovered_without_last_version:
            outcome["is_last_version_fallback"] = True
            outcome["latest_version"] = str(individual_rows[0].get("version"))
        if error:
            outcome["error"] = error[0]
            errors.append({
                "_lum_source_id": task.meter_key(meter_id),
                "mrc_id": task.meter_reading_company_id,
                "meter_ids": [meter_id],
                "request_name": (
                    "approved_meter_latest_version_retry"
                    if meter_id in last_version_attempted
                    else "approved_meter_single_retry"
                ),
                "error": error[0],
                "batch_error": grouped_error,
                "traceback": error[1],
            })
        outcomes.append(outcome)

    return MeterFetchResult(
        rows, outcomes, errors, fallback_count, last_version_fallback_count,
    )
