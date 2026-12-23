"""Mükerrer saat tanısı (v0.1.52.post4) — salt okunur, paylaşıma hiçbir şey yazmaz.

Gerçek veride (2026-11) bazı sayaçların bir ayda 1.440–2.880 saati çıktı: aynı saat için
2–4 satır. Bu betik çoklamanın nerede olduğunu ayırır:

  1. Çekimler: dönemin Ekran 4 çekimleri (tarih, satır).
  2. Ham veri (tüm çekimler birlikte): aynı sayaç-saat birden çok satırsa
       - aynı çekimde aynı kaynak kimliğiyle mi (kaynakta tekrar),
       - farklı çekimlerde aynı kaynak kimliğiyle mi (normal: analiz son çekimi alır),
       - farklı kaynak kimlikleriyle mi (v0.1.52.post5'e kadar analizde de kalıyordu; artık
         saatlik veri sayaç başına en son çekimin tek kaynağıyla okunuyor).
  3. Analizin gördüğü veri (kaynak kimliği başına son çekim — risk analizi ve Analiz
     ekranındaki raporlar aynı birleştirmeyi kullanır): kalan çoklu sayaç-saatler, kaç katlı
     oldukları, değerlerin birebir aynı olup olmadığı ve çoklu satırlar arasında hangi
     sütunların farklı olduğu (versiyon, detay kimliği, tesisat no, kurulu güç …).
  4. En çok satırı olan sayaçlar: kaynak / detay / versiyon / uniqueId / VKN-grup sayıları.
  5. Bu sayaçların Ekran 1 aylık satırları ve Ekran 5 (onaylı sayaç) saatleri.

Kullanım:
  python scripts/diagnose_duplicates.py --config config.toml [--period 2026-11]
      [--kind production|consumption|both] [--top 10] [--timeout-min 15]
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

# Columns that may explain why one meter-hour has several rows (only those present are used).
SUSPECTS = ('version', 'period', '_lum_parent_detail_id', '_lum_source_id', '_lum_extracted_at', 'uniqueId',
            'meterId', 'eic', 'installedPower', 'facilityContractPower', 'meterReadingCompanyId', 'taxNo',
            'groupNo', 'sourceType', 'productionFacilityType')
NAMES = {'production': 'üretim', 'consumption': 'tüketim'}


class _Lines(list):
    def __init__(self, echo=None):
        super().__init__()
        self.echo = echo

    def append(self, line):
        super().append(line)
        if self.echo:
            self.echo(line)

    def __iadd__(self, other):
        for line in other:
            self.append(line)
        return self


def _n(value) -> str:
    return format(int(value or 0), ',').replace(',', '.')


def summarize(layout, config, period: str | None, *, kinds=('production', 'consumption'), top: int = 10,
              echo=None, timeout_s: float = 900.0) -> list[str]:
    from lum_app.analysis.workspace.fields import periods_with_data
    from lum_app.risk.features import _arrow, _meter, _Source
    from lum_app.storage.catalog import RunCatalog
    from lum_app.storage.column_dictionary import ColumnDictionaryStore
    from lum_app.storage.common_fields import CommonFieldStore
    from lum_app.storage.query import QueryEngine, quote_identifier

    catalog = RunCatalog(layout)
    snapshot = ColumnDictionaryStore(layout).read()
    store = CommonFieldStore(layout)
    common = store.fields(store.read())
    periods = periods_with_data(catalog)
    period = period or (periods[0] if periods else None)
    lines = _Lines(echo)
    lines += [f'LUM mükerrer saat tanısı {datetime.now().isoformat(timespec="seconds")}',
              f'dönem {period or "(veri yok)"}']
    if period is None:
        return list(lines)
    engine = QueryEngine(threads=config.desktop.query_threads)
    args = (catalog, engine, config, snapshot, common)
    month_hours = 24 * _days(period)

    def rows(sql):
        """Rows as tuples (None on timeout); columns by position — names may repeat."""
        result = _timed(lambda cancel: _arrow(engine, sql, cancel), timeout_s)
        if result is None:
            return None
        return list(zip(*[column.to_pylist() for column in result.columns]))

    for kind in kinds:
        value_name = config.risk.production_value if kind == 'production' else config.risk.consumption_value
        lines += ['', f'==== Ekran 4 · {NAMES[kind]} ====']
        source = _Source(('hourly_detail', kind), (period,), *args)
        hour = source.hour_column() if source.ok else None
        if not source.ok or hour is None:
            lines.append('veri yok')
            continue
        meter, _ = _meter(source)
        hour_col = hour[0]
        value = source.column(value_name) or 'NULL'
        runs = [r for r in catalog.list_runs(group='hourly_detail', period=period) if kind in r.datasets]

        lines += ['', '== 1. Çekimler ==']
        for run in sorted(runs, key=lambda r: r.extracted_at):
            meta = run.datasets.get(kind, {})
            lines.append(f"{run.run_id} · {run.extracted_at} · {run.status} · "
                         f"{_n(meta.get('rows'))} satır · {len(meta.get('files', []))} dosya")

        # 2. raw rows of every run, with the run id
        parts = []
        for run in runs:
            files = catalog.files(run, kind)
            if files:
                parts.append(f"SELECT *, '{run.run_id}' AS _lum_run FROM ({engine.parquet_source(files)})")
        lines += ['', '== 2. Ham veri (tüm çekimler birlikte) ==']
        if not parts:
            lines.append('dosya yok')
            continue
        raw = ' UNION ALL BY NAME '.join(f'SELECT * FROM ({p})' for p in parts)
        has_source = '_lum_source_id' in source.columns
        source_col = '_lum_source_id' if has_source else 'NULL'
        result = rows(f'''
WITH r AS (SELECT {meter} AS m, {hour_col} AS h, _lum_run, {source_col} AS s FROM ({raw})),
g AS (SELECT m, h, count(*) AS n, count(DISTINCT _lum_run) AS runs, count(DISTINCT s) AS sources
      FROM r WHERE m IS NOT NULL GROUP BY 1, 2)
SELECT (SELECT count(*) FROM r), count(*), count(*) FILTER (WHERE n > 1),
       count(*) FILTER (WHERE n > 1 AND runs = 1 AND sources <= 1),
       count(*) FILTER (WHERE n > 1 AND runs > 1 AND sources <= 1),
       count(*) FILTER (WHERE n > 1 AND sources > 1),
       (SELECT count(*) FROM r WHERE m IS NULL)
FROM g''')
        if result is None:
            lines.append('zaman aşımı')
            continue
        total, pairs, multi, same_run, across_runs, many_sources, no_key = result[0]
        lines += [f'satır {_n(total)} · sayaç-saat {_n(pairs)} · birden çok satırlı sayaç-saat {_n(multi)}',
                  f'  aynı çekimde aynı kaynak kimliğiyle tekrar (kaynakta/çekimde tekrar): {_n(same_run)}',
                  f'  farklı çekimlerde aynı kaynak kimliği (normal; analiz son çekimi alır): {_n(across_runs)}',
                  ('  farklı kaynak kimlikleriyle (post5 öncesi analizde kalıyordu; artık sayaç başına tek kaynak): '
                   f'{_n(many_sources)}'),
                  f'sayaç anahtarı boş satır: {_n(no_key)}']

        lines += ['', '== 3. Analizin gördüğü veri (sayaç başına en son çekim, tek kaynak) ==',
                  '(risk analizi ve Analiz ekranındaki raporlar bu birleştirmeyi kullanır)']
        dedup = f'SELECT * FROM ({source.sql})'
        result = rows(f'''
WITH r AS (SELECT {meter} AS m, {hour_col} AS h, TRY_CAST({value} AS DOUBLE) AS v FROM ({dedup})
           WHERE {meter} IS NOT NULL),
g AS (SELECT m, h, count(*) AS n, count(DISTINCT v) AS values_ FROM r GROUP BY 1, 2),
per_meter AS (SELECT m, count(*) AS rows_, count(DISTINCT h) AS hours_ FROM r GROUP BY 1)
SELECT count(*) FILTER (WHERE n > 1), count(*) FILTER (WHERE n > 1 AND values_ = 1),
       (SELECT count(*) FROM per_meter WHERE rows_ > {month_hours}),
       (SELECT count(*) FROM per_meter WHERE rows_ > hours_),
       (SELECT string_agg(k || ' kat: ' || c, ' · ' ORDER BY k)
        FROM (SELECT n AS k, count(*) AS c FROM g WHERE n > 1 GROUP BY 1))
FROM g''')
        if result is None:
            lines.append('zaman aşımı')
            continue
        multi, identical, over_month, meters_multi, folds = result[0]
        lines += [f'birden çok satırlı sayaç-saat: {_n(multi)} ({folds or "-"})',
                  f'  değeri birebir aynı olan: {_n(identical)} · farklı değerli: {_n((multi or 0) - (identical or 0))}',
                  f'aynı saatte birden çok satırı olan sayaç: {_n(meters_multi)}',
                  f'satır sayısı ayın saatinden ({month_hours}) fazla sayaç: {_n(over_month)}']
        if not multi:
            continue
        present = [c for c in SUSPECTS if c in source.columns]
        if value != 'NULL':
            present.append(value_name)
        checks = ', '.join(
            f'count(*) FILTER (WHERE d_{i} > 1)' for i in range(len(present)))
        distinct = ', '.join(f'count(DISTINCT CAST({quote_identifier(c)} AS VARCHAR)) AS d_{i}'
                             for i, c in enumerate(present))
        result = rows(f'''
WITH r AS NOT MATERIALIZED (SELECT *, {meter} AS _m, {hour_col} AS _h FROM ({dedup}) WHERE {meter} IS NOT NULL),
k AS (SELECT _m, _h FROM r GROUP BY 1, 2 HAVING count(*) > 1),
g AS (SELECT r._m, r._h, {distinct} FROM r JOIN k ON k._m = r._m AND k._h = r._h GROUP BY 1, 2)
SELECT {checks} FROM g''')
        if result is not None:
            lines.append('çoklu sayaç-saatlerde farklı olan sütunlar (kaç sayaç-saatte):')
            differ = [(c, n) for c, n in zip(present, result[0]) if n]
            lines.append('  ' + (' · '.join(f'{c} {_n(n)}' for c, n in differ) or
                                 'hiçbiri (satırlar birebir kopya)'))

        lines += ['', f'== 4. En çok satırı olan {top} sayaç ==']
        extra = {name: (f'count(DISTINCT {quote_identifier(name)})' if name in source.columns else 'NULL')
                 for name in ('_lum_source_id', '_lum_parent_detail_id', 'version', 'uniqueId', 'meterId')}
        group_key = source.key('facility_group')
        power_name = 'installedPower' if kind == 'production' else 'facilityContractPower'
        power = (f"string_agg(DISTINCT CAST({quote_identifier(power_name)} AS VARCHAR), '/')"
                 if power_name in source.columns else 'NULL')
        version_list = (f"string_agg(DISTINCT CAST({quote_identifier('version')} AS VARCHAR), '/')"
                        if 'version' in source.columns else 'NULL')
        result = rows(f'''
SELECT {meter} AS m, count(*) AS n, count(DISTINCT {hour_col}) AS hours_,
       {extra['_lum_source_id']}, {extra['_lum_parent_detail_id']}, {extra['version']},
       {extra['uniqueId']}, {extra['meterId']},
       {f'count(DISTINCT {group_key})' if group_key else 'NULL'}, {power}, {version_list}
FROM ({dedup}) WHERE {meter} IS NOT NULL GROUP BY 1 HAVING count(*) > count(DISTINCT {hour_col})
ORDER BY n DESC, m LIMIT {int(top)}''')
        tops = []
        for m, n, hours_, sources, details, versions, uniques, meter_ids, groups, powers, version_values in \
                result or []:
            tops.append(m)
            lines.append(f'{m}: {_n(n)} satır / {_n(hours_)} saat · kaynak kimliği {_d(sources)} · '
                         f'detay {_d(details)} · versiyon {_d(versions)} ({version_values or "-"}) · '
                         f'uniqueId {_d(uniques)} · Sayaç ID {_d(meter_ids)} · VKN-grup {_d(groups)} · '
                         f'güç {powers or "-"}')
        if not tops:
            continue
        wanted = ', '.join("'" + str(m).replace("'", "''") + "'" for m in tops)

        lines += ['', '== 5. Bu sayaçlar Ekran 1 (aylık) ve Ekran 5 (onaylı sayaç) içinde ==']
        monthly = _Source(('monthly_summary', kind), (period,), *args)
        if monthly.ok:
            m_meter, _ = _meter(monthly)
            versions = (f"string_agg(DISTINCT CAST({quote_identifier('version')} AS VARCHAR), '/')"
                        if 'version' in monthly.columns else 'NULL')
            ids = (f"count(DISTINCT {quote_identifier('id')})" if 'id' in monthly.columns else 'NULL')
            for m, n, details, version_values in rows(
                    f'SELECT {m_meter}, count(*), {ids}, {versions} FROM ({monthly.sql}) '
                    f'WHERE {m_meter} IN ({wanted}) GROUP BY 1 ORDER BY 2 DESC') or []:
                lines.append(f'Ekran 1 {m}: {n} satır · detay kimliği {_d(details)} · '
                             f'versiyon {version_values or "-"}')
        else:
            lines.append('Ekran 1: veri yok')
        found = False
        for group in ('approved_meter_hourly_other', 'approved_meter_hourly'):
            approved = _Source((group, 'meter_hourly'), (period,), *args)
            a_hour = approved.hour_column() if approved.ok else None
            a_meter = approved.key('eic') if approved.ok else None
            if a_hour is None or a_meter is None:
                continue
            found = True
            for m, n, hours_ in rows(
                    f'SELECT {a_meter}, count(*), count(DISTINCT {a_hour[0]}) FROM ({approved.sql}) '
                    f'WHERE {a_meter} IN ({wanted}) GROUP BY 1 ORDER BY 2 DESC') or []:
                lines.append(f'Ekran 5 {m}: {_n(n)} satır / {_n(hours_)} saat')
            break
        if not found:
            lines.append('Ekran 5: veri yok')
    return list(lines)


def _d(value) -> str:
    return '-' if value is None else str(value)


def _days(period: str) -> int:
    import calendar
    return calendar.monthrange(int(period[:4]), int(period[5:7]))[1]


def _timed(function, timeout_s: float):
    import threading

    from lum_app.errors import QueryCancelledError
    from lum_app.storage.query import QueryCancel
    cancel = QueryCancel()
    timer = threading.Timer(max(0.0, timeout_s), cancel.cancel)
    timer.start()
    try:
        return function(cancel)
    except QueryCancelledError:
        return None
    finally:
        timer.cancel()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', default=None)
    parser.add_argument('--kind', choices=('production', 'consumption', 'both'), default='both')
    parser.add_argument('--top', type=int, default=10)
    parser.add_argument('--timeout-min', type=float, default=15.0)
    parser.add_argument('--output-dir', default='lum_health_reports')
    args = parser.parse_args()
    src = Path(__file__).resolve().parents[1] / 'src'
    if src.is_dir():
        sys.path.insert(0, str(src))
    from lum_app.config import load_config
    from lum_app.paths import RootLayout
    from lum_app.storage.mirror import configure_mirror

    config = load_config(args.config)
    configure_mirror(config)                 # read local copies when present (no copying here)
    layout = RootLayout(config.common_root)
    started = time.perf_counter()

    def echo(line):
        print(f'[{time.perf_counter() - started:6.0f} sn] {line}', flush=True)
    kinds = ('production', 'consumption') if args.kind == 'both' else (args.kind,)
    lines = summarize(layout, config, args.period, kinds=kinds, top=args.top, echo=echo,
                      timeout_s=args.timeout_min * 60)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'lum_duplicates_{datetime.now():%Y%m%d_%H%M%S}.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
