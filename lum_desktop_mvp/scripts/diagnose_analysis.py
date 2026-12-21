#!/usr/bin/env python3
"""Read-only: can the v0.1.47 analysis workspace use the shared data?

Reports, for one period (default: the newest):
  * per table: visible / hidden fields, visible fields without a saved definition
  * common field × table matrix: bound / not bound / bound but column missing
  * meter card tables, their properties and (--run) meters with several values
  * saved report counts
  * three sample reports: planner warnings and SQL size; with --run their row
    counts and seconds (monthly tables only; hourly tables are never run here)

No EPYS requests, no writes to the shared root (--run reads without a read
lease for that reason). Results of --run go to the
local cache (analysis_results); the report goes to
lum_health_reports/lum_analysis_<stamp>.txt.

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_analysis.py --config config.toml [--period 2026-11] [--run]
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import time


def _samples():
    from lum_app.analysis.workspace.report import Dim, FieldRef, Value
    production = ('monthly_summary', 'production')
    consumption = ('monthly_summary', 'consumption')
    approved = ('approved_meter', 'approved_meter')
    return [
        ('Okuyan kurum × Σ LÜM tüketim × Σ onaylı kayıplı çekiş',
         (Dim(FieldRef(None, 'reading_company')),),
         (Value(FieldRef(consumption, 'withdrawal'), 'sum', 'LÜM tüketim', 'MWh'),
          Value(FieldRef(approved, 'lossesWithdrawal'), 'sum', 'Onaylı kayıplı çekiş'))),
        ('Dönem × #≠ sayaç', (Dim(FieldRef(None, 'period_month')),),
         (Value(FieldRef(production, 'meterId'), 'distinct_count', 'Sayaç sayısı'),)),
        ('Tesis grubu × Σ üretim', (Dim(FieldRef(None, 'facility_group')),),
         (Value(FieldRef(production, 'supply'), 'sum', 'Üretim'),)),
    ]


def summarize(layout, config, period: str | None, *, run: bool) -> list[str]:
    from lum_app.analysis.workspace.fields import FieldCatalog, load_columns, periods_with_data
    from lum_app.analysis.workspace.planner import plan_report
    from lum_app.analysis.workspace.report import ReportSpec
    from lum_app.analysis.results import materialize
    from lum_app.analysis.workspace.tables import TABLES, table_by_key
    from lum_app.storage.catalog import RunCatalog
    from lum_app.storage.column_dictionary import ColumnDictionaryStore
    from lum_app.storage.column_discovery import fields_from_manifests
    from lum_app.storage.common_fields import CommonFieldStore
    from lum_app.storage.query import QueryCancel, QueryEngine

    catalog = RunCatalog(layout)
    snapshot = ColumnDictionaryStore(layout).read()
    field_store = CommonFieldStore(layout)
    common = field_store.fields(field_store.read())
    periods = periods_with_data(catalog)
    empty = sorted({str(r.period) for r in catalog.list_runs()} - set(periods), reverse=True)
    period = period or (periods[0] if periods else None)
    lines = [f'LUM analiz tanisi {datetime.now().isoformat(timespec="seconds")}',
             f'dönem {period or "(veri yok)"}; tüm dönemler: {", ".join(periods[:12]) or "-"}',
             f'sözlük revizyonu {snapshot["revision"]}']
    if empty:
        lines.append(f'satırsız çekimler (yok sayıldı): {", ".join(empty)}')
    lines += ['', '== Alanlar ==']
    if period is None:
        return lines + ['(çekim yok)']
    fields = FieldCatalog.build(snapshot, common, load_columns(catalog))
    period_columns = {}
    for table in TABLES:
        runs = catalog.list_runs(group=table.group, period=period)
        period_columns[(table.group, table.dataset)] = fields_from_manifests(runs, table.dataset)
    for table in fields.tables():
        visible = fields.table_fields(*table)
        hidden = len(fields.table_fields(*table, include_hidden=True)) - len(visible)
        saved = fields.entries.get(table, {})
        undefined = sum(1 for f in visible if f.key not in saved)
        lines.append(f'{table_by_key(*table).label}: görünen {len(visible)}, gizli {hidden}, '
                     f'tanımsız {undefined}')

    no_data = [t for t in fields.tables() if not period_columns.get(t)]
    if no_data:
        lines += ['', '== Bu dönemde veri olmayan tablolar ==']
        lines += [f'{table_by_key(*t).label}: bu dönemde veri yok' for t in no_data]
    lines += ['', '== Ortak alan × tablo (bu dönem) ==']
    for key in sorted(common):
        cells = []
        for table in fields.tables():
            if table in no_data:
                continue
            entries = snapshot.get('entries', {}).get(table[0], {}).get(table[1], {})
            bound = [c for c, e in entries.items()
                     if any(b.get('field') == key for b in e.get('bindings') or [])]
            if not bound:
                continue
            missing = [c for c in bound if c not in period_columns.get(table, {})]
            state = f"bağlı, sütun yok ({', '.join(missing)})" if missing else 'bağlı'
            cells.append(f'{table_by_key(*table).label}={state}')
        lines.append(f'{key}: ' + ('; '.join(cells) if cells else 'hiçbir tabloda bağlı değil'))

    lines += ['', '== Sayaç kartı ==']
    skip = {'meter_id', 'eic', 'period_month', 'hour', 'detail_id'}
    engine_card = QueryEngine(threads=config.desktop.query_threads)
    for number, table in enumerate(field_store.meter_cards(field_store.read()), 1):
        label = table_by_key(*table).label
        if not period_columns.get(table):
            lines.append(f'{number}. {label}: bu dönemde veri yok')
            continue
        entries = snapshot.get('entries', {}).get(table[0], {}).get(table[1], {})
        bound = sorted({b.get('field') for e in entries.values() for b in e.get('bindings') or []
                        if b.get('field') in common and b.get('field') not in skip})
        lines.append(f'{number}. {label}: ' + (', '.join(common[k].name for k in bound) or
                                               'kart özelliği bağlı değil'))
        if run and bound:
            lines += _card_duplicates(engine_card, catalog, config, snapshot, common, table, period,
                                      bound, period_columns[table])
    reports = _report_counts(layout, config)
    lines += ['', f'Kayıtlı raporlar: kişisel {reports[0]}, ortak {reports[1]}']

    lines += ['', '== Örnek raporlar ==']
    engine = QueryEngine(threads=config.desktop.query_threads)
    for name, rows, values in _samples():
        spec = ReportSpec(periods=(period,), rows=rows, values=values)
        try:
            plan = plan_report(spec, fields, catalog, engine, config, snapshot, common)
        except Exception as exc:  # report the reason, keep going
            lines.append(f'[{name}] planlanamadı: {exc}')
            continue
        line = f'[{name}] SQL {len(plan.sql):,} karakter'.replace(',', '.')
        if plan.warnings:
            line += ' · uyarılar: ' + ' | '.join(plan.warnings)
        if run and not plan.heavy:
            started = time.perf_counter()
            try:
                # No run_read_lease: a lease is a file in the shared root, and
                # this script must not write there. A diagnosis read racing a
                # trash purge only fails this one line.
                result = materialize(engine, plan.sql, config.local_cache, cancel=QueryCancel())
                line = (f'[{name}] satır {result.rows} · {time.perf_counter() - started:.1f} sn · '
                        + line.split('] ', 1)[1])
            except Exception as exc:
                line += f' · çalıştırılamadı: {exc}'
        lines.append(line)
    return lines


def _card_duplicates(engine, catalog, config, snapshot, common, table, period, bound, columns):
    """Meters with several values of a card property in the period (no lease: read-only)."""
    from lum_app.analysis.sources import build_source
    from lum_app.analysis.spec import SourceSpec
    from lum_app.analysis.workspace.planner import _parts
    from lum_app.storage.match_check import key_expression

    def expression(key):
        parts = _parts(snapshot, table, key, common)
        if len(parts) < len(common[key].parts) or any(c not in columns for _p, c, _r in parts):
            return None
        return key_expression(parts, columns)

    meter, month = expression('meter_id') or expression('eic'), expression('period_month')
    if meter is None or month is None:
        return ['   (kart anahtarı: sayaç veya dönem bağlı değil)']
    source, _ = build_source(SourceSpec('dataset', table[0], table[1], (period,)), catalog, engine,
                             config)
    lines = []
    connection = engine.connect()
    try:
        for key in bound:
            value = expression(key)
            if value is None:
                continue
            count = connection.execute(
                f'SELECT count(*) FROM (SELECT 1 FROM ({source}) AS s WHERE {meter} IS NOT NULL '
                f'GROUP BY {meter}, {month} HAVING count(DISTINCT {value}) > 1)').fetchone()[0]
            if count:
                lines.append(f'   {common[key].name}: {count} sayaçta dönem içinde birden fazla değer')
    finally:
        connection.close()
    return lines or ['   dönem içinde çift değer yok']


def _report_counts(layout, config) -> tuple[int, int]:
    from lum_app.analysis.workspace.saved import ReportStore
    try:
        reports = ReportStore(config.local_cache, layout).list()
    except OSError:
        return 0, 0
    return sum(1 for r in reports if not r.shared), sum(1 for r in reports if r.shared)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', default=None)
    parser.add_argument('--run', action='store_true', help='örnek raporları çalıştır (yalnız aylık)')
    parser.add_argument('--output-dir', default='lum_health_reports')
    args = parser.parse_args()
    src = Path(__file__).resolve().parents[1] / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout

    config = load_config(args.config)
    layout = RootLayout(config.common_root)            # no ensure(): read-only
    lines = summarize(layout, config, args.period, run=args.run)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'lum_analysis_{datetime.now():%Y%m%d_%H%M%S}.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
