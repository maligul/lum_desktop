#!/usr/bin/env python3
"""Read-only: is the data ready for the v0.1.49 risk analysis?

For one period (default: newest with data) it reports:
  * sourceType values with meter counts; the configured solar values are marked ✓
  * installed power / contract power coverage in Ekran 1 (empty or 0)
  * region coverage: Ekran 1 meters found in Ekran 2 with a region
  * with --run: the feature table of the period (Ekran 4): meters below
    min_hours, peer-group fallback levels, and each check's finding count + seconds

No EPYS requests, no writes to the shared root (reads without a read lease).
The report goes to lum_health_reports/lum_risk_<stamp>.txt.

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_risk.py --config config.toml [--period 2026-11] [--run]
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import time


def summarize(layout, config, period: str | None, *, run: bool) -> list[str]:
    from lum_app.analysis.workspace.fields import periods_with_data
    from lum_app.risk.checks import CHECKS, _query
    from lum_app.risk.features import _Source, _meter, build_period_features, monthly_totals
    from lum_app.storage.catalog import RunCatalog
    from lum_app.storage.column_dictionary import ColumnDictionaryStore
    from lum_app.storage.common_fields import CommonFieldStore
    from lum_app.storage.query import QueryCancel, QueryEngine

    risk = config.risk
    catalog = RunCatalog(layout)
    snapshot = ColumnDictionaryStore(layout).read()
    store = CommonFieldStore(layout)
    common = store.fields(store.read())
    periods = periods_with_data(catalog)
    period = period or (periods[0] if periods else None)
    lines = [f'LUM risk tanisi {datetime.now().isoformat(timespec="seconds")}',
             f'dönem {period or "(veri yok)"}']
    if period is None:
        return lines
    engine = QueryEngine(threads=config.desktop.query_threads)
    args = (catalog, engine, config, snapshot, common)
    solar = {str(v).strip().lower() for v in risk.solar_source_types}

    def rows(sql):
        with engine.connect() as connection:
            return connection.execute(sql).fetchall()

    lines += ['', '== Kaynak türü değerleri (Ekran 1 aylık üretim) ==']
    production = _Source(('monthly_summary', 'production'), (period,), *args)
    consumption = _Source(('monthly_summary', 'consumption'), (period,), *args)
    approved = _Source(('approved_meter', 'approved_meter'), (period,), *args)
    source = production.raw('source_type') if production.ok else None
    if source is None:
        lines.append('kaynak türü bağlı değil veya üretim verisi yok')
    else:
        meter, _ = _meter(production)
        for value, count in rows(f'SELECT {source} AS s, count(DISTINCT {meter}) FROM ({production.sql}) '
                                 'GROUP BY 1 ORDER BY 2 DESC, 1'):
            mark = ' ✓ güneş' if value is not None and str(value).strip().lower() in solar else ''
            lines.append(f'{value}: {count} sayaç{mark}')
        if not any(str(v).strip().lower() in solar
                   for (v,) in rows(f'SELECT DISTINCT {source} FROM ({production.sql})') if v):
            lines.append(f'UYARI: ayardaki güneş değerleri ({", ".join(risk.solar_source_types)}) '
                         'veride yok; K1 çalışmaz')

    lines += ['', '== Güç sütunları (Ekran 1) ==']
    for label, src, column in (('Üretim kurulu güç', production, risk.installed_power),
                               ('Tüketim sözleşme gücü', consumption, risk.contract_power)):
        col = src.column(column) if src.ok else None
        if col is None:
            lines.append(f'{label}: sütun yok ({column})')
            continue
        meter, _ = _meter(src)
        total, empty = rows(
            f'SELECT count(DISTINCT {meter}), count(DISTINCT {meter}) FILTER '
            f'(WHERE coalesce(TRY_CAST({col} AS DOUBLE), 0) <= 0) FROM ({src.sql})')[0]
        lines.append(f'{label}: {total} sayaç, boş/0: {empty}')

    lines += ['', '== Bölge kapsaması ==']
    region = approved.column(risk.region_columns[0]) if approved.ok and risk.region_columns else None
    if not production.ok or region is None:
        lines.append('Bölge (Ekran 2): onaylı sayaç verisi veya bölge sütunu yok')
    else:
        meter, _ = _meter(production)
        a_eic, a_id = approved.key('eic'), approved.key('meter_id')
        keys = ' UNION '.join(f'SELECT CAST({k} AS VARCHAR) AS k FROM ({approved.sql}) '
                              f'WHERE {region} IS NOT NULL' for k in (a_eic, a_id) if k)
        total, found = rows(f'SELECT count(DISTINCT m), count(DISTINCT m) FILTER (WHERE m IN ({keys})) '
                            f'FROM (SELECT {meter} AS m FROM ({production.sql}))')[0]
        lines.append(f'Bölge (Ekran 2): {found}/{total} üretim sayacında var')

    if run:
        lines += ['', '== Deneme (değişken tablosu + kontroller) ==']
        cancel = QueryCancel()
        common_args = dict(run_catalog=catalog, engine=engine, config=config, snapshot=snapshot,
                           common_fields=common, layout=layout, lease=False)
        started = time.perf_counter()
        tables = [build_period_features(kind, period, cancel=cancel, **common_args)
                  for kind in ('production', 'consumption')]
        import pyarrow as pa
        features = pa.concat_tables([t for t in tables if t.num_rows] or tables[:1],
                                    promote_options='permissive')
        lines.append(f'değişkenler: {features.num_rows} satır · {time.perf_counter() - started:.1f} sn')
        counts = {r['kind']: (r['n'], r['short']) for r in _query(engine, {'f': features}, (
            f'SELECT kind, count(*) AS n, count(*) FILTER (WHERE hours < {int(risk.min_hours)}) AS short '
            'FROM f WHERE kind IS NOT NULL GROUP BY kind')).to_pylist()}
        names = {'production': 'üretim', 'consumption': 'tüketim'}
        lines.append(f'{int(risk.min_hours)} saatten az: ' + ', '.join(
            f'{names[k]} {v[1]}/{v[0]}' for k, v in sorted(counts.items(), reverse=True)))
        lookback = sorted({period, _shift(period, -1), _shift(period, -12)})
        monthly = pa.concat_tables([monthly_totals(k, lookback, **common_args)
                                    for k in ('production', 'consumption')], promote_options='permissive')
        for key, (title, check) in CHECKS.items():
            started = time.perf_counter()
            found, skips = check(engine, features, monthly, risk)
            extra = ', '.join(f'{a}={b}' for a, b in skips.items() if b)
            lines.append(f'{key} {title}: {found.num_rows} bulgu · {time.perf_counter() - started:.1f} sn'
                         + (f' · atlanan: {extra}' if extra else ''))
    return lines


def _shift(period: str, months: int) -> str:
    index = int(period[:4]) * 12 + int(period[5:7]) - 1 + months
    return f'{index // 12:04d}-{index % 12 + 1:02d}'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', default=None)
    parser.add_argument('--run', action='store_true', help='tek dönem değişken + kontrol denemesi')
    parser.add_argument('--output-dir', default='lum_health_reports')
    args = parser.parse_args()
    src = Path(__file__).resolve().parents[1] / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout

    config = load_config(args.config)
    layout = RootLayout(config.common_root)
    lines = summarize(layout, config, args.period, run=args.run)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'lum_risk_{datetime.now():%Y%m%d_%H%M%S}.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
