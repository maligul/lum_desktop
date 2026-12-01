#!/usr/bin/env python3
"""LUM shared-root health and I/O cost diagnosis (READ-ONLY, no EPYS/CAS).

Measures what the desktop GUI pays on the shared folder when it lists runs:
manifest count/size, per-file read latency, RunCatalog cold/warm cost,
tombstone/epoch checks, column dictionary, locks, leases, trash and local
staging leftovers. Optionally samples DuckDB Parquet schema open time.

Guarantees:
  * never calls layout.ensure(), never writes/moves/deletes under common root;
  * never sends HTTP requests; does not ask for username/password;
  * report contains no URLs, credentials or the real root path (<ROOT>).

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_lum_storage.py --config config.toml
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time
from typing import Any, Callable

REPORT_VERSION = 2
PERMANENT_LOCK_FILES = ('catalog-trash-epoch.json',)
PERMANENT_LOCK_SUFFIXES = ('.guard',)  # OS byte-range guards: permanent by design


# ---------------------------------------------------------------- helpers

def validate_output_dir(output: Path, root: Path) -> Path:
    """Reports must stay on the local machine, never inside the shared root."""
    resolved = output.expanduser().resolve()
    try:
        root_resolved = root.expanduser().resolve()
    except OSError:
        root_resolved = root.expanduser().absolute()
    out_text = os.path.normcase(str(resolved)).rstrip('\\/')
    root_text = os.path.normcase(str(root_resolved)).rstrip('\\/')
    if out_text == root_text or out_text.startswith(root_text + os.sep):
        raise ValueError('Rapor klasoru ortak LUM kokunun icinde olamaz; yerel bir klasor secin')
    if str(resolved).startswith('\\\\') or str(resolved).startswith('//'):
        raise ValueError('Rapor klasoru ag yolu (UNC) olamaz; yerel bir klasor secin')
    return resolved


def stats_ms(values: list[float]) -> dict[str, Any]:
    if not values:
        return {'count': 0}
    ordered = sorted(values)

    def pct(p: float) -> float:
        index = min(len(ordered) - 1, max(0, round(p / 100 * (len(ordered) - 1))))
        return round(ordered[index] * 1000, 2)

    return {
        'count': len(ordered),
        'total_ms': round(sum(ordered) * 1000, 1),
        'mean_ms': round(statistics.fmean(ordered) * 1000, 2),
        'p50_ms': pct(50), 'p90_ms': pct(90), 'p99_ms': pct(99),
        'max_ms': round(ordered[-1] * 1000, 2),
    }


def timed(func: Callable[[], Any]) -> tuple[float, Any, str | None]:
    start = time.perf_counter()
    try:
        result = func()
        error = None
    except Exception as exc:  # report, never abort the whole diagnosis
        result = None
        error = f'{type(exc).__name__}: {str(exc)[:200]}'
    return time.perf_counter() - start, result, error


def mask(text: str, root: Path) -> str:
    raw = str(root)
    return text.replace(raw, '<ROOT>') if raw else text


class ReadCounter:
    """Counts read_json calls made by RunCatalog (monkeypatched module attr)."""

    def __init__(self, module) -> None:
        self.module = module
        self.original = module.read_json
        self.calls = 0

    def __enter__(self):
        def counting(path):
            self.calls += 1
            return self.original(path)
        self.module.read_json = counting
        return self

    def __exit__(self, *exc):
        self.module.read_json = self.original
        return False


def tree_size(folder: Path, limit: int = 200_000) -> dict[str, Any]:
    files = 0
    size = 0
    dirs = 0
    stack = [folder]
    truncated = False
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        dirs += 1
                        stack.append(Path(entry.path))
                    else:
                        files += 1
                        try:
                            size += entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
                    if files + dirs >= limit:
                        truncated = True
                        stack.clear()
                        break
        except OSError:
            continue
    return {'files': files, 'dirs': dirs, 'bytes': size, 'truncated': truncated}


def file_ages(folder: Path, now: float) -> list[dict[str, Any]]:
    result = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                result.append({
                    'name': entry.name,
                    'is_dir': entry.is_dir(follow_symlinks=False),
                    'age_hours': round((now - st.st_mtime) / 3600, 2),
                    'bytes': st.st_size,
                })
    except OSError:
        pass
    return sorted(result, key=lambda item: -item['age_hours'])


# ---------------------------------------------------------------- sections

def section_environment() -> dict[str, Any]:
    info: dict[str, Any] = {
        'python': sys.version.split()[0],
        'platform': platform.platform(),
        'machine': platform.machine(),
        'cpu_count': os.cpu_count(),
    }
    for name in ('lum_app', 'PySide6', 'duckdb', 'pyarrow', 'pandas', 'numpy', 'requests', 'xlsxwriter'):
        try:
            module = __import__(name)
            info[f'{name}_version'] = getattr(module, '__version__', 'unknown')
        except Exception as exc:
            info[f'{name}_version'] = f'IMPORT ERROR: {type(exc).__name__}'
    return info


def section_config(config) -> dict[str, Any]:
    services = config.services
    filled = {
        name: bool(str(getattr(services, name, '') or '').strip())
        for name in dir(services)
        if name.endswith('_url') and not name.startswith('_')
    }
    root = str(config.common_root)
    etl = config.etl
    desktop = config.desktop
    return {
        'root_is_unc': root.startswith('\\\\') or root.startswith('//'),
        'root_path_length': len(root),
        'service_urls_filled': filled,
        'cas_url_filled': bool(str(config.auth.cas_url or '').strip()),
        'verify_ssl': config.http.verify_ssl,
        'ca_bundle_set': bool(str(config.http.ca_bundle or '').strip()),
        'etl': {k: getattr(etl, k) for k in dir(etl)
                if not k.startswith('_') and isinstance(getattr(etl, k), (int, float, bool))},
        'desktop': {k: getattr(desktop, k) for k in dir(desktop)
                    if not k.startswith('_') and isinstance(getattr(desktop, k), (int, float, bool))},
        'hourly_staging_dir_set': bool(str(getattr(etl, 'hourly_staging_dir', '') or '').strip()),
    }


def section_latency(layout, repeat: int) -> dict[str, Any]:
    stat_times, exists_times, list_times = [], [], []
    for _ in range(max(5, repeat * 5)):
        t, _, _ = timed(lambda: os.stat(layout.root))
        stat_times.append(t)
        t, _, _ = timed(lambda: (layout.locks / 'catalog-trash-epoch.json').exists())
        exists_times.append(t)
        t, _, _ = timed(lambda: list(os.scandir(layout.locks)) if layout.locks.is_dir() else [])
        list_times.append(t)
    return {
        'root_stat': stats_ms(stat_times),
        'epoch_marker_exists': stats_ms(exists_times),
        'locks_listdir': stats_ms(list_times),
        'note': 'Ortak klasorde tek bir dosya sistemi cagrisinin gidis-donus suresi.',
    }


def section_manifests(layout) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    folder = layout.run_manifests
    if not folder.is_dir():
        return {'error': 'manifests/runs bulunamadi'}, []
    t_glob, paths, err = timed(lambda: sorted(folder.glob('*.json')))
    paths = paths or []
    read_times, sizes, rows = [], [], []
    by_group_status: Counter = Counter()
    files_per_run: list[int] = []
    columns_per_dataset: list[int] = []
    bad = 0
    for path in paths:
        start = time.perf_counter()
        try:
            raw = path.read_bytes()
            data = json.loads(raw.decode('utf-8'))
            elapsed = time.perf_counter() - start
        except Exception:
            bad += 1
            continue
        read_times.append(elapsed)
        sizes.append(len(raw))
        if not isinstance(data, dict):
            bad += 1
            continue
        group = str(data.get('group', '?'))
        status = str(data.get('status', 'unknown'))
        datasets = data.get('datasets') or {}
        file_count = 0
        for meta in datasets.values() if isinstance(datasets, dict) else []:
            if isinstance(meta, dict):
                file_count += len(meta.get('files') or [])
                columns_per_dataset.append(len(meta.get('columns') or []))
        files_per_run.append(file_count)
        by_group_status[(group, status)] += 1
        try:
            age_hours = round((time.time() - path.stat().st_mtime) / 3600, 1)
        except OSError:
            age_hours = None
        rows.append({
            'run_id': str(data.get('run_id', path.stem)), 'group': group,
            'age_hours': age_hours,
            'period': str(data.get('period', '?')), 'status': status,
            'bytes': len(raw), 'read_ms': round(elapsed * 1000, 2),
            'parquet_files': file_count,
        })
    visible = {'success', 'partial', 'stopped_partial'}
    invisible = sum(1 for row in rows if row['status'] not in visible)
    largest = sorted(rows, key=lambda r: -r['bytes'])[:10]
    zombies = [r for r in rows if r['status'] == 'running'
               and r.get('age_hours') is not None and r['age_hours'] >= 24]
    slowest = sorted(rows, key=lambda r: -r['read_ms'])[:10]
    summary = {
        'manifest_count': len(paths),
        'unreadable_count': bad,
        'glob_ms': round(t_glob * 1000, 1),
        'glob_error': err,
        'read_one_by_one': stats_ms(read_times),
        'total_bytes': sum(sizes),
        'size_bytes_p50': int(statistics.median(sizes)) if sizes else 0,
        'size_bytes_max': max(sizes) if sizes else 0,
        'invisible_status_count': invisible,
        'by_group_status': {f'{g}|{s}': n for (g, s), n in sorted(by_group_status.items())},
        'parquet_files_per_run': {
            'p50': int(statistics.median(files_per_run)),
            'max': max(files_per_run),
        } if files_per_run else {},
        'parquet_files_total': sum(files_per_run),
        'columns_per_dataset_max': max(columns_per_dataset) if columns_per_dataset else 0,
        'running_older_than_24h': zombies,
        'largest_manifests': largest,
        'slowest_manifests': slowest,
    }
    return summary, rows


def section_catalog(layout, repeat: int) -> dict[str, Any]:
    from lum_app.storage import catalog as catalog_module
    from lum_app.storage.catalog import RunCatalog
    result: dict[str, Any] = {}

    cold_times, cold_reads = [], []
    for _ in range(repeat):
        RunCatalog(layout).invalidate_cache()
        with ReadCounter(catalog_module) as counter:
            t, runs, err = timed(lambda: RunCatalog(layout, cache_ttl=0).list_runs())
        cold_times.append(t)
        cold_reads.append(counter.calls)
        if err:
            result['cold_error'] = err
    result['list_runs_cold'] = stats_ms(cold_times) | {'read_json_calls': cold_reads[-1] if cold_reads else 0}

    gui = RunCatalog(layout, cache_ttl=10.0)
    gui.invalidate_cache()
    t, _, err = timed(gui.list_runs)
    result['gui_first_list_runs_ms'] = round(t * 1000, 1)
    warm = []
    for _ in range(repeat * 3):
        t, _, _ = timed(gui.list_runs)
        warm.append(t)
    result['gui_warm_list_runs'] = stats_ms(warm)
    for name, func in (('cache_is_stale', gui.cache_is_stale),
                       ('epoch_read', gui._epoch),
                       ('tombstone_listdir', gui._tombstone_ids)):
        values = []
        for _ in range(repeat * 3):
            t, _, err = timed(func)
            values.append(t)
        result[name] = stats_ms(values) | ({'error': err} if err else {})

    # Emulate the selector sequence of each page's reload() (sync on GUI thread).
    groups = sorted({run.group for run in RunCatalog(layout).list_runs(statuses=set())})
    emulation = {}
    for group in groups:
        gui.invalidate_cache()
        with ReadCounter(catalog_module) as counter:
            start = time.perf_counter()
            try:
                periods = gui.periods(group)
                for period in periods[:1]:
                    runs = gui.list_runs(group=group, period=period)
                    if runs:
                        gui.get(runs[0].run_id)
                error = None
            except Exception as exc:
                error = f'{type(exc).__name__}: {str(exc)[:160]}'
            cold = time.perf_counter() - start
        start = time.perf_counter()
        try:
            periods = gui.periods(group)
            for period in periods[:1]:
                runs = gui.list_runs(group=group, period=period)
                if runs:
                    gui.get(runs[0].run_id)
        except Exception:
            pass
        warm_t = time.perf_counter() - start
        emulation[group] = {'cold_ms': round(cold * 1000, 1), 'warm_ms': round(warm_t * 1000, 1),
                            'read_json_calls_cold': counter.calls, 'error': error}
    result['page_reload_emulation'] = emulation
    result['note'] = ('cold = 10 sn onbellek suresi doldugunda ekran gecisinde odenen bedel; '
                      'warm = onbellek gecerliyken bile her secimde odenen bedel.')
    return result


def section_dictionary(layout) -> dict[str, Any]:
    from lum_app.storage.column_dictionary import ColumnDictionaryStore
    store = ColumnDictionaryStore(layout)
    t, snapshot, err = timed(store.read)
    size = None
    try:
        size = store.path.stat().st_size if store.path.exists() else 0
    except OSError:
        pass
    return {
        'read_ms': round(t * 1000, 1), 'bytes': size, 'error': err,
        'entries': len(snapshot.get('entries', {})) if isinstance(snapshot, dict) else None,
        'revision': snapshot.get('revision') if isinstance(snapshot, dict) else None,
    }


def section_housekeeping(layout, config) -> dict[str, Any]:
    now = time.time()
    stale_hours = float(getattr(config.etl, 'lock_stale_hours', 12))
    all_locks = [item for item in file_ages(layout.locks, now) if not item['is_dir']]
    locks = [item for item in all_locks
             if item['name'] not in PERMANENT_LOCK_FILES
             and not item['name'].endswith(PERMANENT_LOCK_SUFFIXES)]
    lease_root = layout.run_leases
    lease_dirs = [item for item in file_ages(lease_root, now) if item['is_dir']]
    lease_files = 0
    oldest_lease_hours = 0.0
    for item in lease_dirs:
        for lease in file_ages(lease_root / item['name'], now):
            lease_files += 1
            oldest_lease_hours = max(oldest_lease_hours, lease['age_hours'])
    trash = layout.trash
    trash_info: dict[str, Any] = {'exists': trash.is_dir()}
    if trash.is_dir():
        top = file_ages(trash, now)
        trash_info['top_level_entries'] = len(top)
        trash_info['tombstones'] = len(file_ages(trash / '_tombstones', now))
        trash_info['tree'] = tree_size(trash, limit=50_000)
    running_jobs = {name: len(file_ages(layout.jobs / name, now))
                    for name in ('pending', 'running', 'completed', 'failed')}
    orphaned = [item['name'] for item in locks if '.orphaned' in item['name'] or '.stale' in item['name']]
    active = [item for item in locks if item['name'] not in orphaned]
    return {
        'lock_files': len(all_locks),
        'permanent_guard_files': len(all_locks) - len(locks),
        'locks_older_than_stale_hours': [i for i in active if i['age_hours'] >= stale_hours][:30],
        'orphaned_or_stale_lock_names': orphaned[:30],
        'read_lease_run_dirs': len(lease_dirs),
        'read_lease_files': lease_files,
        'oldest_read_lease_hours': round(oldest_lease_hours, 2),
        'jobs': running_jobs,
        'trash': trash_info,
    }


def section_local(config) -> dict[str, Any]:
    staging_raw = str(getattr(config.etl, 'hourly_staging_dir', '') or '').strip()
    candidates = []
    if staging_raw:
        candidates.append(('configured_staging', Path(staging_raw)))
    local = os.environ.get('LOCALAPPDATA')
    if local:
        candidates.append(('default_staging', Path(local) / 'LUM' / 'staging'))
        candidates.append(('desktop_cache', Path(local) / 'LUMDesktop' / 'cache'))
    out = {}
    for label, path in candidates:
        out[label] = {'exists': path.is_dir()} | (tree_size(path, limit=50_000) if path.is_dir() else {})
    return out


def section_duckdb(layout, rows: list[dict[str, Any]], max_files: int) -> dict[str, Any]:
    try:
        import duckdb
    except Exception as exc:
        return {'error': f'duckdb import: {exc}'}
    from lum_app.storage.catalog import RunCatalog
    catalog = RunCatalog(layout)
    visible = [r for r in rows if r['status'] in {'success', 'partial', 'stopped_partial'}]
    if not visible:
        return {'skipped': 'gorunur cekim yok'}
    out = {}
    for group in sorted({r['group'] for r in visible}):
        candidate = max((r for r in visible if r['group'] == group), key=lambda r: r['parquet_files'])
        try:
            run = catalog.get(candidate['run_id'])
        except Exception as exc:
            out[group] = {'error': type(exc).__name__}
            continue
        dataset, files = None, []
        for name, meta in run.datasets.items():
            listed = (meta or {}).get('files') or []
            if len(listed) > len(files):
                dataset, files = name, listed
        if not files:
            continue
        paths = [str(layout.root / Path(str(item))).replace('\\', '/') for item in files[:max_files]]
        con = duckdb.connect()
        try:
            t_schema, _, err1 = timed(lambda: con.execute(
                'DESCRIBE SELECT * FROM read_parquet(?, union_by_name=true)', [paths]).fetchall())
            t_count, count, err2 = timed(lambda: con.execute(
                'SELECT count(*) FROM read_parquet(?, union_by_name=true)', [paths]).fetchone())
        finally:
            con.close()
        out[group] = {
            'run_id': run.run_id, 'dataset': dataset, 'files_in_dataset': len(files),
            'sampled_files': len(paths), 'schema_ms': round(t_schema * 1000, 1),
            'count_ms': round(t_count * 1000, 1), 'rows_in_sample': count[0] if count else None,
            'errors': [e for e in (err1, err2) if e],
        }
    return out


class FsCallCounter:
    """Counts metadata calls made by Trash safety checks (diagnosis only)."""

    NAMES = ('is_symlink', 'is_junction', 'resolve', 'is_file', 'is_dir', 'exists')

    def __init__(self) -> None:
        self.counts: Counter = Counter()
        self._originals: dict[str, Any] = {}

    def __enter__(self):
        for name in self.NAMES:
            original = getattr(Path, name, None)
            if original is None:
                continue
            self._originals[name] = original

            def counting(path, *a, _original=original, _name=name, **k):
                self.counts[_name] += 1
                return _original(path, *a, **k)
            setattr(Path, name, counting)
        return self

    def __exit__(self, *exc):
        for name, original in self._originals.items():
            setattr(Path, name, original)
        return False

    def total(self) -> int:
        return sum(self.counts.values())


def _pick_trash_probe_run(rows: list[dict[str, Any]]) -> str | None:
    candidates = [r for r in rows if r['status'] != 'running']
    if not candidates:
        return None
    return min(candidates, key=lambda r: (r['parquet_files'], r['run_id']))['run_id']


def section_trash(layout, rows: list[dict[str, Any]], run_id: str | None,
                  sample: int, timeout: float) -> dict[str, Any]:
    """Read-only replay of Trash pre-move checks. Never locks, moves or writes."""
    import threading
    from lum_app.storage.trash import TrashService
    from lum_app.storage import trash_inventory as inv
    out: dict[str, Any] = {}

    with FsCallCounter() as counter:
        t, items, err = timed(lambda: TrashService(layout).list_items())
    out['list_items'] = {'ms': round(t * 1000, 1), 'items': len(items or []),
                         'fs_calls': counter.total(), 'error': err}

    with FsCallCounter() as counter:
        start = time.perf_counter()
        try:
            retained = list(inv._retained_manifests(layout))
            err = None
        except Exception as exc:
            retained, err = [], f'{type(exc).__name__}: {str(exc)[:160]}'
        elapsed = time.perf_counter() - start
    out['retained_manifests'] = {'ms': round(elapsed * 1000, 1), 'count': len(retained),
                                 'fs_calls': dict(counter.counts), 'error': err}

    paths: list[Path] = []
    for _rid, doc in retained:
        for raw in inv._manifest_files(doc):
            try:
                paths.append(inv._normalized_file_path(layout, raw))
            except Exception:
                continue
    unique_dirs = {path.parent for path in paths}
    sample_paths = paths[:max(1, sample)]
    per_file = []
    with FsCallCounter() as counter:
        for path in sample_paths:
            t0 = time.perf_counter()
            try:
                inv._has_link(path, layout.root)
            except Exception:
                pass
            per_file.append(time.perf_counter() - t0)
    sampled = len(per_file)
    mean = statistics.fmean(per_file) if per_file else 0.0
    out['reference_symlink_check'] = {
        'files_total': len(paths), 'unique_parent_dirs': len(unique_dirs),
        'sampled_files': sampled, 'per_file': stats_ms(per_file),
        'fs_calls_per_file': round(counter.total() / sampled, 1) if sampled else 0,
        'projected_total_s': round(mean * len(paths), 1),
        'note': ('Tasima/kalici silme oncesi diger tum cekimlerin her dosyasi icin '
                 'kok klasore kadar sembolik baglanti kontrolu yapilir.'),
    }

    chosen = run_id if run_id and run_id != 'auto' else _pick_trash_probe_run(rows)
    if chosen:
        stages: list[tuple[str, int, float]] = []
        result: dict[str, Any] = {}
        start = time.perf_counter()

        def progress(stage: str, count: int) -> None:
            stages.append((stage, count, time.perf_counter() - start))

        def run() -> None:
            with FsCallCounter() as counter:
                try:
                    inventory = inv.build_deletion_inventory(layout, chosen, progress=progress)
                    result['inventory'] = {
                        'file_count': inventory.file_count, 'total_bytes': inventory.total_bytes,
                        'shared_references': len(inventory.shared_references),
                        'dependent_runs': len(inventory.dependent_run_ids)}
                except Exception as exc:
                    result['error'] = f'{type(exc).__name__}: {str(exc)[:200]}'
                result['fs_calls'] = dict(counter.counts)
        worker = threading.Thread(target=run, daemon=True, name='LUM-TrashProbe')
        worker.start()
        worker.join(timeout)
        first: dict[str, float] = {}
        last: dict[str, float] = {}
        for stage, _count, at in stages:
            first.setdefault(stage, at)
            last[stage] = at
        out['inventory_probe'] = {
            'run_id': chosen, 'auto_selected': not run_id or run_id == 'auto',
            'timed_out': worker.is_alive(), 'timeout_s': timeout,
            'elapsed_s': round(time.perf_counter() - start, 1),
            'stage_seconds': {k: round(last[k] - first[k], 1) for k in first},
            'stage_start_s': {k: round(v, 1) for k, v in first.items()},
            **result,
        }
    return out


def findings(report: dict[str, Any]) -> list[str]:
    notes = []
    cat = report.get('catalog', {})
    man = report.get('manifests', {})
    cold = cat.get('list_runs_cold', {}).get('mean_ms')
    if cold is not None and cold >= 500:
        notes.append(f'Tum manifest taramasi ortalama {cold:.0f} ms (v0.1.35+: arka planda ve '
                     'artimli calisir; arayuzu dondurmaz, yalniz ilk yuklemeyi geciktirir).')
    inv = man.get('invisible_status_count', 0)
    total = man.get('manifest_count', 0)
    if total and inv / total >= 0.2:
        notes.append(f'{total} manifestin {inv} adedi arayuzde gosterilmeyen durumda '
                     '(failed/running/stopped_empty) ama her taramada yine okunuyor.')
    big = man.get('size_bytes_max', 0)
    if big >= 1_000_000:
        notes.append(f'En buyuk manifest {big/1e6:.1f} MB; dosya listesi buyudukce her okuma pahalilasir.')
    warm = cat.get('gui_warm_list_runs', {}).get('p50_ms')
    if warm is not None and warm >= 30:
        notes.append(f'Onbellek gecerliyken bile list_runs {warm:.0f} ms (epoch + tombstone kontrolu SMB\'ye gidiyor).')
    stale = cat.get('cache_is_stale', {}).get('p50_ms')
    if stale is not None and stale >= 20:
        notes.append(f'Ekran gecisindeki cache_is_stale kontrolu {stale:.0f} ms (ana thread).')
    lat = report.get('latency', {}).get('root_stat', {}).get('p50_ms')
    if lat is not None and lat >= 10:
        notes.append(f'Ortak klasorde tek dosya sistemi cagrisi ~{lat:.0f} ms; cagri sayisi kritik.')
    zombies = man.get('running_older_than_24h') or []
    if zombies:
        notes.append(f'{len(zombies)} cekim 24 saatten uzun suredir "running" gorunuyor '
                     '(yarim kalmis olabilir): ' + ', '.join(z['run_id'] for z in zombies[:5]))
    hk = report.get('housekeeping', {})
    if hk.get('locks_older_than_stale_hours'):
        notes.append(f"{len(hk['locks_older_than_stale_hours'])} aktif kilit dosyasi lock_stale_hours'tan eski.")
    if hk.get('orphaned_or_stale_lock_names'):
        notes.append(f"{len(hk['orphaned_or_stale_lock_names'])} adet .orphaned/.stale kilit artigi var "
                     '(zararsiz; uygulama kapaliyken arsivlenebilir).')
    if hk.get('read_lease_files'):
        notes.append(f"{hk['read_lease_files']} okuma kilidi (lease) duruyor; en eskisi "
                     f"{hk.get('oldest_read_lease_hours')} saat.")
    trash = report.get('trash') or {}
    ref = trash.get('reference_symlink_check') or {}
    if ref.get('projected_total_s', 0) >= 30:
        notes.append(f"Cop Kutusu referans kontrolu tahmini {ref['projected_total_s']:.0f} sn "
                     f"({ref.get('files_total')} dosya x {ref.get('fs_calls_per_file')} dosya sistemi cagrisi).")
    probe = trash.get('inventory_probe') or {}
    if probe.get('timed_out'):
        notes.append(f"Cop Kutusu envanter provasi {probe.get('timeout_s')} sn icinde bitmedi.")
    elif probe.get('elapsed_s', 0) >= 30:
        notes.append(f"Cop Kutusu envanter provasi {probe['elapsed_s']} sn surdu.")
    if not notes:
        notes.append('Belirgin esik asimi yok; UI izleme (watch_lum_ui) sonuclari belirleyici olacak.')
    return notes


def main() -> int:
    parser = argparse.ArgumentParser(description='LUM shared-root read-only health diagnosis')
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--output-dir', default='lum_health_reports')
    parser.add_argument('--repeat', type=int, default=3, help='olcum tekrari (1-10)')
    parser.add_argument('--duckdb-sample', action='store_true',
                        help='her grubun en buyuk cekiminden Parquet sema/okuma suresi olc')
    parser.add_argument('--duckdb-max-files', type=int, default=50)
    parser.add_argument('--trash', action='store_true',
                        help='Cop Kutusu tasima oncesi kontrollerinin salt okunur provasi')
    parser.add_argument('--trash-run-id', default='auto',
                        help='envanter provasi icin Run ID (varsayilan: en kucuk cekim)')
    parser.add_argument('--trash-sample', type=int, default=500)
    parser.add_argument('--trash-timeout', type=float, default=900.0)
    args = parser.parse_args()
    if not 1 <= args.repeat <= 10:
        parser.error('repeat 1-10 olmali')

    src = Path.cwd() / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout

    config = load_config(args.config)
    layout = RootLayout(config.common_root)  # NOTE: no ensure(); read-only
    output = validate_output_dir(Path(args.output_dir), layout.root)
    if not layout.root.is_dir():
        print('Ortak kok bulunamadi veya erisilemiyor (config kontrol edilmeli).')
        return 2

    report: dict[str, Any] = {
        'report_version': REPORT_VERSION,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'read_only': True, 'epys_requests': 0,
    }
    steps = [
        ('environment', lambda: section_environment()),
        ('config', lambda: section_config(config)),
        ('latency', lambda: section_latency(layout, args.repeat)),
    ]
    rows: list[dict[str, Any]] = []
    total_start = time.perf_counter()
    for name, func in steps:
        print(f'[{name}] ...', flush=True)
        t, value, err = timed(func)
        report[name] = value if err is None else {'error': err}
    print('[manifests] ...', flush=True)
    t, value, err = timed(lambda: section_manifests(layout))
    if err is None:
        report['manifests'], rows = value
    else:
        report['manifests'] = {'error': err}
    for name, func in (('catalog', lambda: section_catalog(layout, args.repeat)),
                       ('dictionary', lambda: section_dictionary(layout)),
                       ('housekeeping', lambda: section_housekeeping(layout, config)),
                       ('local', lambda: section_local(config))):
        print(f'[{name}] ...', flush=True)
        t, value, err = timed(func)
        report[name] = value if err is None else {'error': err}
    if args.duckdb_sample:
        print('[duckdb] ...', flush=True)
        t, value, err = timed(lambda: section_duckdb(layout, rows, args.duckdb_max_files))
        report['duckdb'] = value if err is None else {'error': err}
    if args.trash:
        print('[trash] ... (salt okunur prova; uzun surebilir)', flush=True)
        t, value, err = timed(lambda: section_trash(layout, rows, args.trash_run_id,
                                                    args.trash_sample, args.trash_timeout))
        report['trash'] = value if err is None else {'error': err}
        trash = report['trash']
        print(f"  list_items: {trash.get('list_items')}")
        print(f"  manifest tarama: {trash.get('retained_manifests')}")
        print(f"  referans kontrolu: {trash.get('reference_symlink_check')}")
        print(f"  envanter provasi: {trash.get('inventory_probe')}")
    report['diagnosis_seconds'] = round(time.perf_counter() - total_start, 1)
    report['findings'] = findings(report)

    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    json_path = output / f'lum_health_{stamp}.json'
    text = mask(json.dumps(report, ensure_ascii=False, indent=2, default=str), layout.root)
    json_path.write_text(text, encoding='utf-8')

    cat = report.get('catalog', {}) if isinstance(report.get('catalog'), dict) else {}
    man = report.get('manifests', {}) if isinstance(report.get('manifests'), dict) else {}
    print('\n===== LUM SAGLIK OZETI =====')
    print(f"Manifest: {man.get('manifest_count')}  toplam {man.get('total_bytes', 0)/1e6:.1f} MB  "
          f"gorunmeyen durum: {man.get('invisible_status_count')}")
    print(f"Manifest okuma: {man.get('read_one_by_one')}")
    print(f"Soguk tam tarama (list_runs): {cat.get('list_runs_cold')}")
    print(f"Sicak list_runs: {cat.get('gui_warm_list_runs')}")
    print(f"cache_is_stale: {cat.get('cache_is_stale')}")
    for group, item in (cat.get('page_reload_emulation') or {}).items():
        print(f'  ekran yenileme ({group}): {item}')
    print('Bulgular:')
    for note in report['findings']:
        print(' -', note)
    print(f'\nRapor: {json_path}')
    print('Paylasmadan once dosyayi gozden gecirin (run_id ve donem bilgisi icerir; URL/parola icermez).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
