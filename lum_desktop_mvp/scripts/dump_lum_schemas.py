#!/usr/bin/env python3
"""Read-only: column names and types of the newest run of every LUM screen.

Writes no data values except ONE example value for date/time-like columns
(to see their format, e.g. '2026-08-01T00:00:00+03:00'). No EPYS requests,
no writes to the shared root. Output: lum_health_reports/lum_schemas_*.txt

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\dump_lum_schemas.py --config config.toml
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re
import sys

TIME_HINT = re.compile(r'date|time|hour|saat|tarih|period|donem|dönem|day|_at$', re.IGNORECASE)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--output-dir', default='lum_health_reports')
    args = parser.parse_args()
    src = Path.cwd() / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout
    from lum_app.storage.catalog import RunCatalog
    from lum_app.storage.query import QueryEngine, quote_identifier

    config = load_config(args.config)
    layout = RootLayout(config.common_root)          # no ensure(): read-only
    if not layout.run_manifests.is_dir():
        print('Ortak kok bulunamadi; config kontrol edilmeli.')
        return 2
    catalog = RunCatalog(layout)
    engine = QueryEngine(threads=4)
    runs = catalog.list_runs()
    groups = sorted({run.group for run in runs})
    lines = [f'LUM sema dokumu {datetime.now().isoformat(timespec="seconds")}', '']
    for group in groups:
        candidates = [r for r in runs if r.group == group]
        run = max(candidates, key=lambda r: (r.period, r.extracted_at or ''))
        lines.append(f'=== {group}  (donem {run.period}, run {run.run_id})')
        for dataset, meta in sorted(run.datasets.items()):
            try:
                files = catalog.files(run, dataset)
            except Exception as exc:
                lines.append(f'  [{dataset}] dosyalar okunamadi: {type(exc).__name__}')
                continue
            if not files:
                continue
            rows = (meta or {}).get('rows')
            sql = engine.parquet_source(files[:3])
            try:
                columns = engine.columns(sql)
            except Exception as exc:
                lines.append(f'  [{dataset}] sema okunamadi: {type(exc).__name__}: {str(exc)[:120]}')
                continue
            lines.append(f'  [{dataset}]  satir(manifest)={rows}  dosya={len(files)}')
            with engine.connect() as con:
                for col in columns:
                    example = ''
                    if TIME_HINT.search(col.name):
                        try:
                            value = con.execute(
                                f'SELECT {quote_identifier(col.name)} FROM ({sql}) t '
                                f'WHERE {quote_identifier(col.name)} IS NOT NULL LIMIT 1').fetchone()
                            example = f'   ornek: {value[0]!r}' if value else ''
                        except Exception:
                            example = ''
                    lines.append(f'    {col.name:<45} {col.data_type}{example}')
        lines.append('')
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f'lum_schemas_{datetime.now():%Y%m%d_%H%M%S}.txt'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    print(f'\nKaydedildi: {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
