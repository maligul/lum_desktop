#!/usr/bin/env python3
"""Read-only: is the data ready for the v0.1.49 risk analysis?

For one period (default: newest with data) it reports:
  * sourceType values with meter counts; the configured solar values are marked ✓
  * installed power / contract power coverage in Ekran 1 (empty or 0)
  * city coverage: Ekran 1 meters found in Ekran 2 with a city (22.12: `region` is always TR1)
  * monthly data coverage of the last 13 months: Ekran 1 / Ekran 4 / Ekran 5 fetched,
    and the number of irregularity records (Ekran 1 · Usulsüzlük) per month
  * with --run: the feature table of the period (Ekran 4): meters below
    min_hours, peer-group fallback levels, and each check's finding count + seconds;
    v0.1.51: K5 lookback months, irregular groups → meters, signatures, K5 and K6

No EPYS requests, no writes to the shared root (reads without a read lease).
The report goes to lum_health_reports/lum_risk_<stamp>.txt.

Usage (project folder):
  .\\.venv\\Scripts\\python.exe scripts\\diagnose_risk.py --config config.toml [--period 2026-11] [--run] [--mirror]
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path


def summarize(layout, config, period: str | None, *, run: bool, echo=None,
              timeout_s: float = 900.0, mirror=None) -> list[str]:
    from lum_app.analysis.workspace.fields import periods_with_data
    from lum_app.risk.checks import CHECKS, _query
    from lum_app.risk.features import _arrow, _meter, _Source, build_period_features, monthly_totals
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
    lines = _Lines(echo)
    lines += [f'LUM risk tanisi {datetime.now().isoformat(timespec="seconds")}',
              f'dönem {period or "(veri yok)"}']
    if period is None:
        return list(lines)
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
    unique = production.column('uniqueId') if production.ok else None
    if unique is not None:
        # 22.12: Ekran 4 had only 40Z production values — are tesisat no'lu (arazi) plants in Ekran 1 at all?
        land, total = rows(
            f"SELECT count(DISTINCT {unique}) FILTER (WHERE NOT regexp_full_match(upper(CAST({unique} AS VARCHAR)), "
            f"'40[A-Z][0-9A-Z-]{{13}}')), count(DISTINCT {unique}) FROM ({production.sql})")[0]
        lines.append(f"Ekran 1 üretim, tesisat no'lu (40Z olmayan) uniqueId: {land}/{total} sayaç")

    lines += ['', '== Şehir kapsaması ==']
    region = approved.column(risk.city_column) if approved.ok and risk.city_column else None
    if not production.ok or region is None:
        lines.append('Şehir (Ekran 2): onaylı sayaç verisi veya şehir sütunu yok')
    else:
        meter, _ = _meter(production)
        a_eic, a_id = approved.key('eic'), approved.key('meter_id')
        keys = ' UNION '.join(f'SELECT CAST({k} AS VARCHAR) AS k FROM ({approved.sql}) '
                              f'WHERE {region} IS NOT NULL' for k in (a_eic, a_id) if k)
        total, found = rows(f'SELECT count(DISTINCT m), count(DISTINCT m) FILTER (WHERE m IN ({keys})) '
                            f'FROM (SELECT {meter} AS m FROM ({production.sql}))')[0]
        lines.append(f'Şehir (Ekran 2): {found}/{total} üretim sayacında var')

    lines += ['', '== Aylık veri kapsaması (son 13 ay) ==']
    approved_groups = ('approved_meter_hourly_other', 'approved_meter_hourly')
    for month in [_shift(period, -k) for k in range(13)]:
        def has(*groups, m=month):
            return '✓' if any(catalog.list_runs(group=g, period=m) for g in groups) else '–'
        records = 0
        if catalog.list_runs(group='monthly_summary', period=month):
            irr = _Source(('monthly_summary', 'irregularity'), (month,), *args)
            if irr.ok:
                records = rows(f'SELECT count(*) FROM ({irr.sql})')[0][0]
        lines.append(f"{month}: Ekran 1 {has('monthly_summary')} · Ekran 4 {has('hourly_detail')} · "
                     f'Ekran 5 {has(*approved_groups)} · usulsüzlük kaydı {records}')

    if run:
        lines += ['', '== Deneme (değişken tablosu + kontroller) ==',
                  f'(her adım en fazla {timeout_s / 60:.0f} dk; aşan adım "zaman aşımı" yazar ve atlanır)']
        if mirror is not None:
            from lum_app.risk.run import RiskContext, mirror_period
            from lum_app.storage.mirror import set_default_mirror
            started = time.perf_counter()
            mirror_period(mirror, RiskContext(catalog, engine, config, snapshot, common, layout), period,
                          ('production', 'consumption'), QueryCancel(), lambda *a: None, lease=False)
            set_default_mirror(mirror)          # the steps below read the local copies
            usage = mirror.usage()
            lines.append(f"{period} yerele alındı: {time.perf_counter() - started:.1f} sn · "
                         f"önbellek {usage['runs']} çekim, {usage['bytes'] / 1e6:,.0f} MB".replace(',', '.'))
            args = (catalog, engine, config, snapshot, common)
        hourly = {k: _Source(('hourly_detail', k), (period,), *args) for k in ('production', 'consumption')}
        for kind, src in hourly.items():
            if src.ok:
                result = _timed(lambda c, s=src: _arrow(engine, f'SELECT count(*) AS n FROM ({s.sql})', c),
                                timeout_s)
                count = 'zaman aşımı' if result is None else f'{result.to_pylist()[0]["n"]:,}'.replace(',', '.')
                lines.append(f'Ekran 4 satır sayısı: {kind} {count}')
        _solar_profile(lines, engine, hourly.get('production'), risk, timeout_s)
        common_args = dict(run_catalog=catalog, engine=engine, config=config, snapshot=snapshot,
                           common_fields=common, layout=layout, lease=False)
        import pyarrow as pa
        tables = []
        for kind in ('production', 'consumption'):
            lines.append(f'{kind}: değişkenler hesaplanıyor…')
            started = time.perf_counter()
            table = _timed(lambda cancel, k=kind: build_period_features(k, period, cancel=cancel,
                                                                         **common_args), timeout_s)
            if table is None:
                lines.append(f'{kind}: zaman aşımı ({timeout_s / 60:.0f} dk)')
                continue
            lines.append(f'{kind}: {table.num_rows} sayaç · {time.perf_counter() - started:.1f} sn')
            if table.num_rows:
                tables.append(table)
        if not tables:
            lines.append('değişken tablosu yok; kontroller atlandı')
            return list(lines)
        features = pa.concat_tables(tables, promote_options='permissive')
        counts = {r['kind']: (r['n'], r['short']) for r in _query(engine, {'f': features}, (
            f'SELECT kind, count(*) AS n, count(*) FILTER (WHERE hours < {int(risk.min_hours)}) AS short '
            'FROM f WHERE kind IS NOT NULL GROUP BY kind')).to_pylist()}
        names = {'production': 'üretim', 'consumption': 'tüketim'}
        lines.append(f'{int(risk.min_hours)} saatten az: ' + ', '.join(
            f'{names[k]} {v[1]}/{v[0]}' for k, v in sorted(counts.items(), reverse=True)))
        # v0.1.52: power limit (LÜM is clipped at the power in EPYS; Ekran 5 is raw)
        power = {r['kind']: r for r in _query(engine, {'f': features}, (
            'SELECT kind, count(*) FILTER (WHERE power_kw > 0) AS powered, '
            'count(*) FILTER (WHERE over_power_hours > 0) AS over_any, '
            f'count(*) FILTER (WHERE over_power_hours >= {int(risk.k9_over_hours)}) AS over_k9, '
            'count(*) FILTER (WHERE cap_hours > 0) AS cap_any, '
            f'count(*) FILTER (WHERE cap_hours >= {int(risk.k9_cap_hours)}) AS cap_k9, '
            'coalesce(sum(over_power_kwh), 0) AS over_kwh FROM f WHERE kind IS NOT NULL GROUP BY kind')
        ).to_pylist()}
        for kind in ('production', 'consumption'):
            if kind in power:
                r = power[kind]
                cap = (f" · tavan saati olan {r['cap_any']} (≥{int(risk.k9_cap_hours)} saat: {r['cap_k9']})"
                       if kind == 'production' else ' · (tüketim kırpılmaz; tavan saati bakılmaz)')
                lines.append(f"Güç sınırı ({names[kind]}, gücü bilinen {r['powered']}): güç üstü saati olan "
                             f"{r['over_any']} (≥{int(risk.k9_over_hours)} saat: {r['over_k9']}, toplam fazla "
                             f"{format(round(r['over_kwh']), ',').replace(',', '.')} kWh){cap}")
        # v0.1.52.post1: is "over the power" real or a unit error (power in MW/kVA, value in kWh)?
        buckets = ("CASE WHEN peak_to_power < 1.1 THEN '1–1,1' WHEN peak_to_power < 2 THEN '1,1–2' "
                   "WHEN peak_to_power < 10 THEN '2–10' WHEN peak_to_power < 100 THEN '10–100' "
                   "WHEN peak_to_power < 1000 THEN '100–1000' ELSE '≥1000' END")
        for kind in ('production', 'consumption'):
            dist = _query(engine, {'f': features}, (
                f"SELECT {buckets} AS b, count(*) AS n, sum(over_power_kwh) AS kwh FROM f "
                f"WHERE kind = '{kind}' AND over_power_hours > 0 GROUP BY 1 ORDER BY min(peak_to_power)")).to_pylist()
            if dist:
                lines.append(f'  {names[kind]} güç üstü, en yüksek saat ÷ güç: ' + ' · '.join(
                    f"{r['b']}: {r['n']} sayaç ({format(round(r['kwh'] or 0), ',').replace(',', '.')} kWh)"
                    for r in dist))
                firms = _query(engine, {'f': features}, (
                    f"SELECT coalesce(reading_company_name, reading_company, '?') AS c, count(*) AS n FROM f "
                    f"WHERE kind = '{kind}' AND over_power_hours > 0 GROUP BY 1 ORDER BY 2 DESC LIMIT 8")
                ).to_pylist()
                lines.append(f'  {names[kind]} güç üstü, okuyan kurum: '
                             + ', '.join(f"{r['c']} {r['n']}" for r in firms))
                for r in _query(engine, {'f': features}, (
                        f"SELECT meter, power_kw, max_kwh, over_power_hours, hours FROM f "
                        f"WHERE kind = '{kind}' AND over_power_hours > 0 "
                        f"ORDER BY over_power_kwh DESC LIMIT 5")).to_pylist():
                    lines.append(f"    örnek {r['meter']}: güç {r['power_kw']:g} kW · en yüksek saat "
                                 f"{r['max_kwh']:.1f} kWh · güç üstü {r['over_power_hours']}/{r['hours']} saat")
        month_hours = _query(engine, {'f': features}, (
            "SELECT kind, count(*) FILTER (WHERE hours > 24 * day(last_day(strptime(period || '-01', '%Y-%m-%d')))) "
            "AS n, max(hours) AS most FROM f GROUP BY kind")).to_pylist()
        extra_hours = {r['kind']: r for r in month_hours}
        lines.append('Ayın saatinden fazla saat (aynı saatte birden çok kayıt): ' + ', '.join(
            f"{names[k]} {extra_hours.get(k, {}).get('n', 0)}"
            + (f" (en çok {extra_hours[k]['most']} saat)" if extra_hours.get(k, {}).get('n') else '')
            for k in ('production', 'consumption')))
        classes = _query(engine, {'f': features}, (
            "SELECT facility_class AS c, count(*) AS n, min(meter) AS first, max(meter) AS last FROM f "
            "WHERE kind = 'production' GROUP BY 1 ORDER BY 1")).to_pylist()
        lines.append('Üretim sınıfı (değerin 40Z kalıbına göre): ' + ' · '.join(
            f"{r['c']} {r['n']} (ör. {r['first']}, {r['last']})" for r in classes))
        before = [_shift(period, -k) for k in range(int(risk.k5_before_months), 0, -1)]
        lookback = sorted({period, _shift(period, -12)} | {_shift(period, -k)
                                                            for k in range(1, len(before) + 2)})
        monthly = pa.concat_tables([monthly_totals(k, lookback, **common_args)
                                    for k in ('production', 'consumption')], promote_options='permissive')
        # v0.1.54: 21 distribution regions (OSB / BÖLGE MÜDÜRLÜĞÜ → ED of their city)
        from lum_app.risk.regions import add_distribution_region, approved_company_cities
        cities = approved_company_cities((period,), **common_args)
        features, region_info = add_distribution_region(engine, features, cities)
        mapped = region_info['mapped']
        lines.append(f"Dağıtım bölgesi: ED {region_info['ed']} · ED altına alınan OSB {mapped['OSB']}, "
                     f"BÖLGE MÜDÜRLÜĞÜ {mapped['BÖLGE MÜDÜRLÜĞÜ']}, diğer {mapped['diğer']} · eşlenemeyen "
                     f"{len(region_info['unmapped'])}"
                     + (f" ({', '.join(region_info['unmapped'][:10])}"
                        + (' …' if len(region_info['unmapped']) > 10 else '') + ')'
                        if region_info['unmapped'] else '')
                     + f" · toplam bölge {region_info['regions']}")
        # v0.1.53/54 K10: solar plants vs their class in their distribution region, per day and hour
        from lum_app.risk.baseline import solar_baseline
        from lum_app.risk.features import add_baseline
        started = time.perf_counter()
        regions = features.filter(pa.compute.equal(features.column('kind'), 'production')).select(
            ['meter', 'distribution_region'])
        base = _timed(lambda cancel: solar_baseline(period, settings=risk, cancel=cancel, regions=regions,
                                                    **common_args), timeout_s)
        if base is None:
            lines.append('K10 baz profili: zaman aşımı')
        else:
            features = add_baseline(engine, features, base)
            refs = _query(engine, {'b': base}, (
                "SELECT count(*) AS n, count(*) FILTER (WHERE starts_with(baseline_scope, 'bölge')) AS local, "
                "count(*) FILTER (WHERE starts_with(baseline_scope, 'Türkiye')) AS national, "
                "round(median(baseline_level), 3) AS level, round(median(baseline_corr), 3) AS corr FROM b")
            ).to_pylist()[0]
            lines.append(f"K10 baz profili: {refs['n']} güneş santrali · bölge referanslı {refs['local']}, "
                         f"Türkiye geneli referanslı {refs['national']} · ortanca seviye {refs['level']}, "
                         f"ortanca biçim benzerliği {refs['corr']} · {time.perf_counter() - started:.1f} sn")
            # 23.12: rooftop looked 0,37 of land per kW (uploads are raw) — which side carries it?
            classes = _query(engine, {'f': features}, (
                "SELECT facility_class AS c, count(*) AS n, round(median(capacity_factor), 4) AS cf, "
                "round(quantile_cont(capacity_factor, 0.9), 4) AS cf90, round(median(power_kw), 1) AS kw, "
                "round(median(peak_to_power), 3) AS peak, round(median(baseline_land_level), 3) AS land, "
                "count(*) FILTER (WHERE capacity_factor < 0.03) AS low "
                "FROM f WHERE kind = 'production' AND baseline_level IS NOT NULL GROUP BY 1 ORDER BY 1")).to_pylist()
            for r in classes:
                lines.append(f"  sınıf {r['c']}: {r['n']} güneş santrali · ortanca kurulu güç {r['kw']} kW · "
                             f"aylık kapasite faktörü ortanca {r['cf']} (%90'lık {r['cf90']}) · en yüksek saat ÷ güç "
                             f"ortanca {r['peak']} · kapasite faktörü < 0,03 olan {r['low']} · araziye göre "
                             f"kW başına üretim {r['land']}")
            by_region = _query(engine, {'f': features}, (
                "SELECT distribution_region AS r, count(*) FILTER (WHERE facility_class = 'arazi') AS land, "
                "round(median(baseline_land_level) FILTER (WHERE facility_class = 'çatı'), 3) AS ratio "
                "FROM f WHERE kind = 'production' AND baseline_level IS NOT NULL GROUP BY 1 "
                "ORDER BY land DESC LIMIT 25")).to_pylist()
            lines.append('  bölge (arazi santral, çatı ÷ arazi): ' + ', '.join(
                f"{r['r']} {r['land']} ({r['ratio']})" for r in by_region))
        for key, (title, check) in CHECKS.items():
            started = time.perf_counter()
            found, skips = check(engine, features, monthly, risk)
            if key == 'K10' and found.num_rows:
                level = sum(1 for d in found.column('deviation').to_pylist() if d is not None
                            and abs(d) >= float(risk.k10_min_deviation))
                skips = {**skips, 'seviye': level, 'yalnız_biçim': found.num_rows - level}
            extra = ', '.join(f'{a}={b}' for a, b in skips.items() if b)
            lines.append(f'{key} {title}: {found.num_rows} bulgu · {time.perf_counter() - started:.1f} sn'
                         + (f' · {"ayrım" if key == "K10" else "atlanan"}: {extra}' if extra else ''))
        _k5_k6(lines, before, features, monthly, catalog, engine, mirror, common_args, risk, timeout_s,
               context_args=(catalog, engine, config, snapshot, common, layout))
    return list(lines)


def _skip_text(value) -> str:
    if isinstance(value, dict):
        return ', '.join(f'{k}={_skip_text(v)}' for k, v in value.items() if v)
    if isinstance(value, (list, tuple)):
        return ', '.join(str(v) for v in value)
    return str(value)


def _k5_k6(lines, before, features, monthly, catalog, engine, mirror, common_args, risk, timeout_s,
           context_args) -> None:
    """v0.1.51: K5 lookback months + irregularity similarity, K6 Isolation Forest."""
    import pyarrow as pa

    from lum_app.risk.features import add_mom_ratio, build_period_features
    from lum_app.risk.irregularity import check_irregularity_similarity, combine, irregular_meters
    from lum_app.risk.model import check_isolation_forest
    from lum_app.storage.query import QueryCancel
    marks, tables = [], []
    for month in before:
        if not catalog.list_runs(group='hourly_detail', period=month):
            marks.append(f'{month} –')
            continue
        if mirror is not None:
            from lum_app.risk.run import RiskContext, mirror_period
            mirror_period(mirror, RiskContext(*context_args), month, ('production', 'consumption'),
                          QueryCancel(), lambda *a: None, lease=False)
        started = time.perf_counter()
        built = []
        for kind in ('production', 'consumption'):
            table = _timed(lambda cancel, k=kind, m=month: build_period_features(
                k, m, cancel=cancel, **common_args), timeout_s)
            if table is None:
                built = None
                break
            if table.num_rows:
                built.append(table)
        if built is None:
            marks.append(f'{month} zaman aşımı')
            continue
        tables += built
        marks.append(f'{month} ✓ {time.perf_counter() - started:.0f} sn')
    lines.append('K5 geçmiş aylar: ' + ', '.join(marks))
    features = add_mom_ratio(engine, features, monthly)
    history = (add_mom_ratio(engine, pa.concat_tables(tables, promote_options='permissive'), monthly)
               if tables else features.schema.empty_table())
    pool = combine(features, history)
    started = time.perf_counter()
    irregular, stats = irregular_meters((sorted(set(features.column('period').to_pylist())) + before), pool,
                                        **common_args)
    lines.append(f"Usulsüzlük kaydı: {stats['records']} · tesisi bulunamayan: {stats['groups_without_meter']} · "
                 f'usulsüz tesis-ay: {irregular.num_rows} · {time.perf_counter() - started:.1f} sn')
    started = time.perf_counter()
    found, skips, info = check_irregularity_similarity(engine, features, history, irregular, risk)
    extra = _skip_text(skips)
    lines.append(f'K5 Usulsüzlük benzerliği: {found.num_rows} bulgu · {time.perf_counter() - started:.1f} sn · '
                 f"usulsüz örnek (anlamlı değişim): {_skip_text(info['signatures']) or '0'}"
                 + (f' · atlanan: {extra}' if extra else ''))
    started = time.perf_counter()
    found, skips, stats = check_isolation_forest(features, risk)
    extra = _skip_text(skips)
    lines.append(f'K6 Isolation Forest: {found.num_rows} bulgu · {time.perf_counter() - started:.1f} sn'
                 + (f' · atlanan: {extra}' if extra else ''))
    for row in stats.to_pylist():
        lines.append(f"  model {row['model']}: {row['rows']} tesis-ay, {row['triggered']} bulgu"
                     + (f", genel modelle {row['fallback_rows']}" if row['fallback_rows'] else '')
                     + f" · değişkenler: {row['features']}")


def _solar_profile(lines, engine, src, risk, timeout_s) -> None:
    """Average solar output per local hour: the peak should be ~12-13 and the night window ~0.
    A shifted peak means the hour stamps are not in local time (21.12: K1 flagged ~8 % of plants)."""
    from lum_app.analysis.formula import local_time_sql
    from lum_app.risk.features import _arrow
    lines.append('')
    lines.append('== Güneş saatlik profili (yerel saat) ==')
    if src is None or not src.ok:
        lines.append('saatlik üretim verisi yok')
        return
    value, hour, kind = src.column(risk.production_value), src.hour_column(), src.raw('source_type')
    if value is None or hour is None or kind is None:
        lines.append('değer, saat veya kaynak türü bağı yok')
        return
    time = local_time_sql(hour[0], hour[1])
    solar = ', '.join("'" + str(v).strip().lower().replace("'", "''") + "'" for v in risk.solar_source_types)
    night = ', '.join(str(int(h)) for h in risk.night_hours)
    sql = (f'SELECT hour({time}) AS hh, avg(TRY_CAST({value} AS DOUBLE)) AS avg_kwh, '
           f'count(*) FILTER (WHERE TRY_CAST({value} AS DOUBLE) > 0) AS positive, count(*) AS n '
           f'FROM ({src.sql}) AS s WHERE lower(trim({kind})) IN ({solar}) GROUP BY 1 ORDER BY 1')
    result = _timed(lambda c: _arrow(engine, sql, c), timeout_s)
    if result is None:
        lines.append(f'zaman aşımı ({timeout_s / 60:.0f} dk)')
        return
    rows = [r for r in result.to_pylist() if r['hh'] is not None]
    if not rows:
        lines.append('güneş satırı yok')
        return
    peak = max(rows, key=lambda r: (r['avg_kwh'] or 0))
    lines.append(f"en yüksek ortalama: {peak['hh']:02d}:00 ({(peak['avg_kwh'] or 0):.2f} kWh) — "
                 'öğlen 11–14 arası beklenir')
    for row in rows:
        mark = ' (gece)' if row['hh'] in risk.night_hours else ''
        lines.append(f"{row['hh']:02d}:00 ort {(row['avg_kwh'] or 0):8.3f} kWh · veriş olan "
                     f"{row['positive']:,}/{row['n']:,}{mark}".replace(',', '.'))
    positive_night = sum(r['positive'] for r in rows if r['hh'] in risk.night_hours)
    lines.append(f'gece saatlerinde veriş görülen sayaç-saat: {positive_night:,}'.replace(',', '.'))


class _Lines(list):
    """A list that also prints each line as it is added (so a slow step shows where it is)."""

    def __init__(self, echo=None) -> None:
        super().__init__()
        self._echo = echo

    def append(self, line) -> None:
        super().append(line)
        if self._echo is not None:
            self._echo(line)

    def __iadd__(self, other):
        for line in other:
            self.append(line)
        return self


def _timed(function, timeout_s: float):
    """Run function(cancel) and cancel it after timeout_s; None on timeout."""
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


def _shift(period: str, months: int) -> str:
    index = int(period[:4]) * 12 + int(period[5:7]) - 1 + months
    return f'{index // 12:04d}-{index % 12 + 1:02d}'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config.toml')
    parser.add_argument('--period', default=None)
    parser.add_argument('--run', action='store_true', help='tek dönem değişken + kontrol denemesi')
    parser.add_argument('--mirror', action='store_true',
                        help='--run öncesi dönemin çekimlerini yerel önbelleğe kopyala (yalnız bu bilgisayara yazar)')
    parser.add_argument('--timeout-min', type=float, default=15.0,
                        help='--run adımlarında adım başına en fazla dakika (varsayılan 15)')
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
    mirror = None
    if args.mirror:
        from lum_app.storage.mirror import LocalMirror
        mirror = LocalMirror(config.local_cache, max_bytes=int(config.desktop.mirror_max_gb * 10**9))
    lines = summarize(layout, config, args.period, run=args.run, echo=echo,
                      timeout_s=args.timeout_min * 60, mirror=mirror)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'lum_risk_{datetime.now():%Y%m%d_%H%M%S}.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'\nRapor: {target}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
