"""Compare hourly production/consumption API latency on a small source-ID sample.

Reads existing monthly Parquet files. Live requests run only with --execute.
Never writes hourly ETL data or changes completed-ID checkpoints.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import getpass
import json
import os
import random
import re
import statistics
import math
import threading
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lum_app.api.auth import Credentials, TgtProvider
from lum_app.api.client import ApiClient
from lum_app.atomic import atomic_write_json
from lum_app.config import AppConfig, load_config
from lum_app.etl.concurrency import bounded_parallel_map
from lum_app.etl.helpers import distinct_values
from lum_app.storage.catalog import RunCatalog
from lum_app.paths import RootLayout, normalize_period

DATASETS = ("production", "consumption")


def sample_ids(ids: list[Any], count: int, seed: int) -> list[Any]:
    """Select reproducibly across all stored IDs, without repeating an ID."""
    unique = {str(source_id): source_id for source_id in ids}
    ordered = [unique[key] for key in sorted(unique)]
    return random.Random(seed).sample(ordered, min(count, len(ordered)))


def error_category(error: Exception) -> str:
    """Keep service codes but never write full errors, URLs, response data or tokens."""
    message = str(error)
    http = re.search(r"\bHTTP\s+(\d{3})\b", message)
    code = re.search(r'"errorCode"\s*:\s*"([A-Za-z0-9()_-]+)"', message)
    if http:
        return f"HTTP {http.group(1)}" + (f" {code.group(1)}" if code else "")
    if "Read timed out" in message or "ReadTimeout" in message:
        return "Read timed out"
    if "ConnectTimeout" in message or "Connection timed out" in message:
        return "Connect timed out"
    if "ConnectionError" in message or "Connection aborted" in message:
        return "Connection error"
    if "Sayfalama güvenlik sınırını aştı" in message:
        return "Page limit reached"
    if "aynı sayfayı tekrar döndürdü" in message:
        return "Repeated page"
    if "body.content.items yok" in message:
        return "Unexpected response schema"
    return type(error).__name__


def fetch_one(
    client: ApiClient,
    config: AppConfig,
    dataset: str,
    source_id: Any,
    *,
    max_pages: int,
) -> dict[str, Any]:
    """Use the same POST payload and pagination as screen 4; discard response rows."""
    size = config.etl.hourly_page_size
    payload = {
        config.services.hourly_parameter_for(dataset): source_id,
        "page": {"number": 1, "size": size},
    }
    record: dict[str, Any] = {
        "dataset": dataset,
        "source_id": str(source_id),
        "status": "success",
        "error_category": "",
        "pages": 0,
        "rows": 0,
        "page_seconds": [],
    }
    started = perf_counter()
    try:
        pages = client.iter_pages(
            config.services.hourly_url_for(dataset), payload,
            page_size=size, max_pages=max_pages, method="POST",
        )
        while True:
            page_started = perf_counter()
            scope = (client.diagnostic_context(dataset=dataset, source_id=str(source_id),
                                               page=record['pages'] + 1)
                     if hasattr(client, 'diagnostic_context') else nullcontext())
            try:
                with scope:
                    _page, items, _total = next(pages)
            except StopIteration:
                break
            record["page_seconds"].append(round(perf_counter() - page_started, 3))
            record["pages"] += 1
            record["rows"] += len(items)
        if record["rows"] == 0:
            record["status"] = "empty"
    except Exception as exc:
        record["status"] = "error"
        record["error_category"] = error_category(exc)
    finally:
        record["seconds"] = round(perf_counter() - started, 3)
    return record


def percentile(values: list[float], percent: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int((len(ordered) - 1) * percent + 0.5)))]


def summarize(records: list[dict[str, Any]], dataset: str) -> dict[str, Any]:
    subset = [record for record in records if record["dataset"] == dataset]
    successful = [record for record in subset if record["status"] == "success"]
    seconds = [record["seconds"] for record in successful]
    all_seconds = [record["seconds"] for record in subset]
    return {
        "dataset": dataset,
        "sampled": len(subset),
        "success": len(successful),
        "empty": sum(record["status"] == "empty" for record in subset),
        "errors": dict(Counter(record["error_category"] for record in subset
                               if record["status"] == "error")),
        "success_median_seconds": round(statistics.median(seconds), 2) if seconds else None,
        "success_p90_seconds": round(percentile(seconds, 0.9), 2) if seconds else None,
        "all_max_seconds": round(max(all_seconds), 2) if all_seconds else None,
        "success_avg_rows": round(statistics.mean(record["rows"] for record in successful), 1)
        if successful else None,
        "success_avg_pages": round(statistics.mean(record["pages"] for record in successful), 2)
        if successful else None,
        "multi_page_ids": sum(record["pages"] > 1 for record in subset),
    }


def resolve_sample(
    config: AppConfig, layout: RootLayout, period: str,
    datasets: tuple[str, ...], count: int, seed: int,
) -> tuple[str, dict[str, list[Any]], dict[str, int]]:
    """Freeze the monthly source once before sampling any datasets."""
    catalog = RunCatalog(layout)
    source = catalog.latest("monthly_summary", period)
    selected: dict[str, list[Any]] = {}
    totals: dict[str, int] = {}
    for dataset in datasets:
        files = catalog.files(source, dataset)
        ids = distinct_values(files, config.columns.detail_id_for(dataset))
        if not ids:
            raise ValueError(f"{dataset} / {period}: kaynak ID listesi boş.")
        totals[dataset] = len(set(str(item) for item in ids))
        selected[dataset] = sample_ids(ids, count, seed + DATASETS.index(dataset))
    return source.run_id, selected, totals


def parse_worker_levels(value: str | None, fallback: int) -> tuple[int, ...]:
    """Parse strictly ordered, distinct worker levels in the supported range."""
    if value is None:
        values = (fallback,)
    else:
        parts = value.split(',')
        if not parts or any(not part.strip().isdigit() for part in parts):
            raise ValueError('Worker seviyeleri 1..20 arasında virgülle ayrılmış sayılar olmalı.')
        values = tuple(int(part) for part in parts)
    if len(set(values)) != len(values) or any(not 1 <= n <= 20 for n in values):
        raise ValueError('Worker seviyeleri 1..20 olmalı ve tekrar etmemeli.')
    return values


def _linear_percentile(values: list[float], proportion: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    point = (len(ordered) - 1) * proportion
    low = math.floor(point)
    high = math.ceil(point)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (point - low), 4)


def summarize_round(
    records: list[dict[str, Any]], *, dataset: str, workers: int,
    elapsed_seconds: float,
) -> dict[str, Any]:
    subset = [r for r in records if r['dataset'] == dataset]
    successful = [r for r in subset if r['status'] == 'success']
    seconds = [r['seconds'] for r in successful]
    result = summarize(records, dataset)
    result.update({
        'workers': workers,
        'elapsed_seconds': round(elapsed_seconds, 4),
        'success_per_second': round(len(successful) / elapsed_seconds, 4) if elapsed_seconds > 0 else None,
        'completed_per_second': round(len(subset) / elapsed_seconds, 4) if elapsed_seconds > 0 else None,
        'rows_per_second': round(sum(r['rows'] for r in successful) / elapsed_seconds, 4) if elapsed_seconds > 0 else None,
        'success_mean_seconds': round(statistics.mean(seconds), 4) if seconds else None,
        'p50_seconds': _linear_percentile(seconds, 0.5),
        'p90_seconds': _linear_percentile(seconds, 0.9),
        'p95_seconds': _linear_percentile(seconds, 0.95),
        'p99_seconds': _linear_percentile(seconds, 0.99),
        'success_max_seconds': max(seconds) if seconds else None,
        'percentile_method': 'linear_interpolation_n_minus_1',
    })
    return result


def run_round(
    client: ApiClient, config: AppConfig, tasks: list[tuple[str, Any]], *,
    workers: int, max_pages: int,
) -> tuple[list[dict[str, Any]], float]:
    """Run the same in-memory task list, without writing any ETL data."""
    records: list[dict[str, Any]] = []
    started = perf_counter()

    def request(task: tuple[str, Any]) -> dict[str, Any]:
        dataset, source_id = task
        return fetch_one(client, config, dataset, source_id, max_pages=max_pages)

    for task, future in bounded_parallel_map(request, tasks, max_workers=workers, pending_factor=2):
        try:
            record = future.result()
        except Exception as exc:
            record = {'dataset': task[0], 'source_id': str(task[1]), 'status': 'error',
                      'error_category': error_category(exc), 'pages': 0, 'rows': 0,
                      'seconds': 0., 'page_seconds': []}
        records.append(record)
        print(f"{len(records):>3}/{len(tasks)} {record['dataset']}: "
              f"{record['seconds']:.2f} sn; {record['pages']} sayfa; "
              f"{record['rows']} satır; {record['status']} {record['error_category']}")
    return records, perf_counter() - started


def write_report(path: Path, report: dict[str, Any]) -> None:
    """Persist only this explicitly requested JSON path via atomic replacement."""
    atomic_write_json(path, report)


def _api_timing_summary(events: list[dict[str, Any]]) -> dict[str, Any]:
    timing_keys = ('tgt_seconds', 'http_seconds', 'json_seconds', 'validation_seconds')
    result: dict[str, Any] = {
        'events': len(events),
        'auth_refresh_attempts': sum(e.get('result') == 'auth_refresh' for e in events),
        'unknown_transport_retry_events': sum(e.get('transport_retry_count') is None for e in events),
        'known_transport_retries': sum(e.get('transport_retry_count') or 0 for e in events),
        'total_body_bytes': sum(e.get('body_bytes') or 0 for e in events),
    }
    for key in timing_keys:
        numbers = [e[key] for e in events if isinstance(e.get(key), (int, float))]
        result[f'{key}_sum'] = round(sum(numbers), 4)
        result[f'{key}_p95'] = _linear_percentile(numbers, .95)
    return result


def execute_rounds(
    client: ApiClient, config: AppConfig, tasks: list[tuple[str, Any]],
    levels: tuple[int, ...], max_pages: int, report: dict[str, Any],
    output: Path | None, events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Sequentially compare levels and stop the experiment after any error."""
    if not tasks:
        raise ValueError('Kaynak ID listesi boş; canlı teşhis başlatılmadı.')
    datasets = tuple(dict.fromkeys(dataset for dataset, _ in tasks))
    for round_index, workers in enumerate(levels, start=1):
        print(f"\n=== Tur {round_index}/{len(levels)}: {workers} worker ===")
        event_start = len(events) if events is not None else 0
        records, elapsed = run_round(client, config, tasks, workers=workers, max_pages=max_pages)
        summary = [summarize_round(records, dataset=dataset, workers=workers,
                                   elapsed_seconds=elapsed) for dataset in datasets]
        if len(datasets) > 1:
            for item in summary:
                item['rate_caveat'] = 'Shared wall clock: mixed dataset rates are not independent.'
        selected_events = events[event_start:] if events is not None else []
        round_data = {
            'round_index': round_index, 'workers': workers,
            'elapsed_seconds': round(elapsed, 4), 'summary': summary,
            'requests': records, 'api_events': list(selected_events),
            'api_timing_summary': _api_timing_summary(selected_events),
            'diagnostic_lost_count': getattr(client, 'diagnostic_lost_count', 0),
        }
        report.setdefault('rounds', []).append(round_data)
        report['summary'] = summary
        report['requests'] = records
        report['workers'] = workers
        report['elapsed_seconds'] = round(elapsed, 4)
        errors = sum(record['status'] == 'error' for record in records)
        report['stop_reason'] = 'round_errors' if errors else None
        if output is not None:
            write_report(output, report)
        print('Tur özeti:', json.dumps(summary, ensure_ascii=False, indent=2))
        if errors:
            print(f'Tur {round_index}: {errors} hatalı ID var; sonraki worker seviyesi çalıştırılmadı.')
            break
    if report.get('stop_reason') is None:
        report['stop_reason'] = 'all_rounds_completed'
        if output is not None:
            write_report(output, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', required=True, help='YYYY-AA')
    parser.add_argument('--dataset', choices=('both', *DATASETS), default='both')
    parser.add_argument('--per-dataset', type=int, default=12, choices=range(1, 51), metavar='1..50')
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 21), metavar='1..20')
    parser.add_argument('--worker-levels', help='Sıralı worker seviyeleri, örn: 4,8,12')
    parser.add_argument('--seed', type=int, default=20261008)
    parser.add_argument('--max-pages', type=int, default=3, choices=range(1, 11), metavar='1..10')
    parser.add_argument('--max-attempts', type=int, default=1, choices=range(1, 6), metavar='1..5')
    parser.add_argument('--read-timeout', type=int, default=None)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--execute', action='store_true', help='Örneklenmiş canlı POST isteklerini başlat')
    args = parser.parse_args()
    if args.read_timeout is not None and args.read_timeout < 1:
        parser.error('--read-timeout en az 1 saniye olmalı')
    try:
        levels = parse_worker_levels(args.worker_levels, args.workers)
    except ValueError as exc:
        parser.error(str(exc))
    config = load_config(args.config)
    datasets = DATASETS if args.dataset == 'both' else (args.dataset,)
    config.require_urls(*(f'hourly_{dataset}_url' for dataset in datasets))
    period = normalize_period(args.period)
    monthly_run_id, selected, totals = resolve_sample(
        config, RootLayout(config.common_root), period, datasets, args.per_dataset, args.seed
    )
    for dataset in datasets:
        print(f"{dataset}: toplam {totals[dataset]:,} kaynak ID; örnek {len(selected[dataset])}")
    tasks = [(dataset, source_id) for dataset in datasets for source_id in selected[dataset]]
    random.Random(args.seed + 7).shuffle(tasks)
    print(f'Dönem: {period}; kaynak aylık özet run: {monthly_run_id}; '
          f'worker turları: {levels}; sayfa boyutu: {config.etl.hourly_page_size}; '
          f'en çok {args.max_pages} sayfa/ID; '
          f'en çok {args.max_attempts} uygulama transport denemesi/istek; '
          f'okuma timeout: {args.read_timeout or config.http.read_timeout_seconds} sn.')
    print('Transport retry ve TGT yenileme fiziksel HTTP istek sayısını artırabilir.')
    if not args.execute:
        print('Önizleme tamamlandı. TGT/API isteği ve rapor yazımı yapılmadı. '
              '--execute ekleyerek çalıştırın.')
        return

    username = os.environ.get(config.auth.username_env) or input('EPYS kullanıcı adı: ')
    password = getpass.getpass('EPYS parola (gizli): ')
    config.http.max_attempts = args.max_attempts
    if args.read_timeout is not None:
        config.http.read_timeout_seconds = args.read_timeout
    provider = TgtProvider(config.auth, config.http, Credentials(username, password))
    events: list[dict[str, Any]] = []
    event_lock = threading.Lock()

    def collect(event: dict[str, Any]) -> None:
        with event_lock:
            events.append(event)

    client = ApiClient(config.http, provider, diagnostic_sink=collect)
    report: dict[str, Any] = {
        'schema_version': 2,
        'period': period,
        'source_monthly_run_id': monthly_run_id,
        'sample_per_dataset': args.per_dataset,
        'sample_ids_by_dataset': {dataset: [str(x) for x in selected[dataset]] for dataset in datasets},
        'dataset_selection': args.dataset,
        'worker_levels': list(levels),
        'workers': levels[0],
        'page_size': config.etl.hourly_page_size,
        'max_pages': args.max_pages,
        'max_attempts': args.max_attempts,
        'read_timeout_seconds': config.http.read_timeout_seconds,
        'measurements': 'Includes first-request connection/auth effects; no hidden warm-up request.',
        'transport_retries': 'Per-event retries unknown where null; max_attempts is not physical request count.',
        'rounds': [], 'summary': [], 'requests': [], 'stop_reason': None,
    }
    execute_rounds(client, config, tasks, levels, args.max_pages, report, args.output, events)
    print('En yavaş 5 ID (son tur):')
    for record in sorted(report['requests'], key=lambda item: item['seconds'], reverse=True)[:5]:
        print(f"{record['dataset']}: {record['source_id']} — "
              f"{record['seconds']:.2f} sn, {record['pages']} sayfa, "
              f"{record['rows']} satır, {record['status']} {record['error_category']}")
    if args.output:
        print('Yerel rapor:', args.output)


if __name__ == '__main__':
    main()
