#!/usr/bin/env python3
"""Read-only: how fast can this PC read one period's Parquet from the share?

For each table of one period it reports, from the run manifests (instant):
  runs, files, total size, rows; then times four reading stages, each with a
  time limit (a stage over the limit prints "zaman aşımı" and the probe moves on):
    1 meta sayım          count(*) of the raw files (Parquet footers only)
    2 dar okuma           two narrow columns (_lum_source_id, _lum_extracted_at) fully read
    3 güncel sürüm sayımı count(*) through the "latest extraction per source" view
    4 değer toplamı       sum of one value column through that view
and an MB/s estimate for stage 2. For hourly tables two more stages:
    5 yerel kopya         copy the largest files (≤ 300 MB) to the LOCAL cache, MB/s and an
                          estimate for the whole table
    6 yerel dar okuma     the narrow read on those local copies (then they are deleted) Lines print as they are produced.

No EPYS requests and no writes to the shared root. The report goes to
lum_health_reports/lum_read_speed_<stamp>.txt.

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_read_speed.py --config config.toml [--period 2026-11] [--timeout-min 10]
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import threading
import time

DEFAULT_TABLES = (('monthly_summary', 'production'), ('hourly_detail', 'production'),
                  ('hourly_detail', 'consumption'), ('approved_meter_hourly_other', 'meter_hourly'))
VALUE_COLUMNS = ('supply', 'withdrawal', 'lossesSupply', 'lossesWithdrawal')


class _Lines(list):
    def __init__(self, echo=None) -> None:
        super().__init__()
        self._echo = echo

    def append(self, line) -> None:
        super().append(line)
        if self._echo is not None:
            self._echo(line)


def _timed(engine, sql: str, timeout_s: float):
    """(value, seconds) or (None, seconds) on timeout."""
    from lum_app.errors import QueryCancelledError
    from lum_app.risk.features import _arrow
    from lum_app.storage.query import QueryCancel
    cancel = QueryCancel()
    timer = threading.Timer(max(0.0, timeout_s), cancel.cancel)
    started = time.perf_counter()
    timer.start()
    try:
        table = _arrow(engine, sql, cancel)
        return table.to_pylist()[0], time.perf_counter() - started
    except QueryCancelledError:
        return None, time.perf_counter() - started
    finally:
        timer.cancel()


def summarize(layout, config, period: str | None, *, echo=None, timeout_s: float = 600.0,
              tables=DEFAULT_TABLES, mirror=None) -> list[str]:
    import duckdb

    from lum_app.analysis.sources import HOURLY_GROUPS
    from lum_app.analysis.workspace.fields import periods_with_data
    from lum_app.storage.catalog import RunCatalog
    from lum_app.storage.query import QueryEngine, quote_identifier

    lines = _Lines(echo)
    catalog = RunCatalog(layout)
    period = period or (periods_with_data(catalog) or [None])[0]
    engine = QueryEngine(threads=config.desktop.query_threads)
    with engine.connect() as connection:
        memory = connection.execute("SELECT current_setting('memory_limit')").fetchone()[0]
        temp = connection.execute("SELECT current_setting('temp_directory')").fetchone()[0]
    lines.append(f'LUM okuma hızı tanısı {datetime.now().isoformat(timespec="seconds")}')
    lines.append(f'dönem {period} · DuckDB {duckdb.__version__} · threads {engine.threads} · '
                 f'bellek sınırı {memory} · geçici klasör {temp or "(yok)"}')
    lines.append(f'her adım en fazla {timeout_s / 60:.0f} dk')
    if mirror is not None:
        usage = mirror.usage()
        lines.append(f"Yerel önbellek: {usage['runs']} çekim, {usage['files']} dosya, "
                     f"{usage['bytes'] / 1e9:.2f} GB ({mirror.root})")
    else:
        lines.append('Yerel önbellek: kapalı')
    if period is None:
        return list(lines)
    for group, dataset in tables:
        runs = [r for r in catalog.list_runs(group=group, period=period) if dataset in r.datasets]
        lines.append('')
        if not runs:
            lines.append(f'{group}/{dataset}: bu dönemde çekim yok')
            continue
        if group not in HOURLY_GROUPS:
            runs = sorted(runs, key=lambda r: (r.extracted_at or '', r.run_id))[-1:]
        files = [f for r in runs for f in catalog.share_files(r, dataset)]   # always the share here
        size = 0
        for path in files:
            try:
                size += Path(path).stat().st_size
            except OSError:
                pass
        rows = sum(int((r.datasets.get(dataset) or {}).get('rows', 0) or 0) for r in runs)
        megabytes = f'{size / 1e6:,.0f}'.replace(',', '.')
        lines.append(f'{group}/{dataset}: {len(runs)} çekim, {len(files)} dosya, {megabytes} MB')
        lines.append(f'  satır (manifest): {rows:,}'.replace(',', '.'))
        if mirror is not None:
            local = sum(1 for r in runs for f in catalog.share_files(r, dataset) if mirror.local_path(r, f))
            lines.append(f'  yerelde: {local}/{len(files)} dosya')
        raw = engine.parquet_source(files)
        names = {c.name for c in engine.columns(raw)}
        value = next((c for c in VALUE_COLUMNS if c in names), None)
        latest = engine.latest_per_source(raw) if group in HOURLY_GROUPS else raw
        stages = [('1 meta sayım', f'SELECT count(*) AS n FROM ({raw})')]
        if {'_lum_source_id', '_lum_extracted_at'} <= names:
            stages.append(('2 dar okuma', f'SELECT count(DISTINCT _lum_source_id) AS sources, '
                                         f'max(_lum_extracted_at) AS latest FROM ({raw})'))
        stages.append(('3 güncel sürüm sayımı', f'SELECT count(*) AS n FROM ({latest})'))
        if value is not None:
            stages.append(('4 değer toplamı', f'SELECT sum(TRY_CAST({quote_identifier(value)} AS DOUBLE)) '
                                             f'AS total FROM ({latest})'))
        for name, sql in stages:
            result, seconds = _timed(engine, sql, timeout_s)
            if result is None:
                lines.append(f'  {name}: zaman aşımı ({seconds / 60:.1f} dk)')
                continue
            text = ', '.join(f'{k}={v:,}'.replace(',', '.') if isinstance(v, int) else f'{k}={v}'
                             for k, v in result.items())
            speed = ''
            if name.startswith('2') and seconds > 0 and size:
                speed = f' · ~{size / 1e6 / seconds:,.0f} MB/sn üst sınır'.replace(',', '.')
            lines.append(f'  {name}: {seconds:.1f} sn · {text}{speed}')
        if group in HOURLY_GROUPS:
            _copy_stages(lines, engine, config, files, size, timeout_s)
    return list(lines)


COPY_LIMIT_BYTES = 300_000_000


def _copy_stages(lines, engine, config, files, total_size, timeout_s) -> None:
    """Copy the largest files (≤ 300 MB) to the LOCAL cache, time it, read them locally, delete."""
    import shutil
    target = Path(config.local_cache) / 'read_speed_probe'
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    try:
        chosen, size = [], 0
        for path in sorted(files, key=lambda f: -_size(f)):
            if chosen and size + _size(path) > COPY_LIMIT_BYTES:
                break
            chosen.append(path)
            size += _size(path)
        started = time.perf_counter()
        copies = []
        for index, path in enumerate(chosen):
            if time.perf_counter() - started > timeout_s:
                break
            copy = target / f'{index:04d}.parquet'
            shutil.copyfile(path, copy)
            copies.append(copy)
        seconds = max(time.perf_counter() - started, 1e-6)
        copied = sum(c.stat().st_size for c in copies)
        rate = copied / 1e6 / seconds
        estimate = total_size / 1e6 / rate if rate > 0 else 0
        lines.append(f'  5 yerel kopya: {len(copies)} dosya, {copied / 1e6:.0f} MB, {seconds:.1f} sn · '
                     f'~{rate:.1f} MB/sn · tablonun tamamı ~{estimate / 60:.1f} dk')
        if copies:
            local = engine.parquet_source(copies)
            result, read = _timed(engine, f'SELECT count(*) AS n, count(DISTINCT _lum_source_id) AS sources '
                                          f'FROM ({local})', timeout_s)
            if result is None:
                lines.append(f'  6 yerel dar okuma: zaman aşımı ({read / 60:.1f} dk)')
            else:
                lines.append(f'  6 yerel dar okuma: {read:.1f} sn · n={result["n"]:,}'.replace(',', '.')
                             + f' · yerelde ~{copied / 1e6 / max(read, 1e-6):,.0f} MB/sn'.replace(',', '.'))
    finally:
        shutil.rmtree(target, ignore_errors=True)


def _size(path) -> int:
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', default=None)
    parser.add_argument('--timeout-min', type=float, default=10.0)
    parser.add_argument('--output-dir', default='lum_health_reports')
    args = parser.parse_args()
    src = Path(__file__).resolve().parents[1] / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout

    config = load_config(args.config)
    layout = RootLayout(config.common_root)
    started = time.perf_counter()

    def echo(line):
        print(f'[{time.perf_counter() - started:6.0f} sn] {line}', flush=True)
    from lum_app.storage.mirror import LocalMirror
    mirror = (LocalMirror(config.local_cache, max_bytes=int(config.desktop.mirror_max_gb * 10**9))
              if config.desktop.mirror_enabled else None)
    lines = summarize(layout, config, args.period, echo=echo, timeout_s=args.timeout_min * 60,
                      mirror=mirror)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'lum_read_speed_{datetime.now():%Y%m%d_%H%M%S}.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
