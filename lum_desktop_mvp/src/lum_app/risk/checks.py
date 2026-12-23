"""Explainable risk checks over the meter-month feature table (v0.1.49, spec §6).

Every check returns only the triggered (kind, meter, period) rows, each with a
score in 0–1, a Turkish reason and the peer group used; plus a dict of skip
counts (rows the check could not judge). Statistics are robust: z-scores use
median and MAD (scaled 1.4826); if MAD is 0, the mean absolute deviation
(scaled 1.2533) is used; if that is 0 too, the row is not judged.
"""
from __future__ import annotations

from typing import Callable

import pyarrow as pa

from lum_app.config import RiskConfig

# v0.1.53: deviation = signed fraction from the reference (−0,35 = %35 below); NULL where not meaningful
FINDING_COLUMNS = ('kind', 'meter', 'period', 'check', 'score', 'triggered', 'reason', 'peer_group', 'deviation')
NO_CITY = '(şehir yok)'


def _literal(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _query(engine, tables: dict[str, pa.Table], sql: str) -> pa.Table:
    with engine.connect() as connection:
        for name, table in tables.items():
            connection.register(name, table)
        result = connection.execute(sql)
        to_table = getattr(result, 'to_arrow_table', None) or result.fetch_arrow_table
        return to_table()


def _finding_select(check: str, where: str = 'true', deviation: str = 'NULL') -> str:
    return (f"SELECT CAST(kind AS VARCHAR) AS kind, CAST(meter AS VARCHAR) AS meter, "
            f"CAST(period AS VARCHAR) AS period, {_literal(check)} AS \"check\", "
            f"CAST(score AS DOUBLE) AS score, true AS triggered, CAST(reason AS VARCHAR) AS reason, "
            f"CAST(peer_group AS VARCHAR) AS peer_group, CAST({deviation} AS DOUBLE) AS deviation "
            f"FROM found WHERE {where} ORDER BY kind, meter, period")


def _number(expr: str, decimals: int = 0) -> str:
    """Turkish thousands with '.' (e.g. 51.200); decimals use '.' as in the reasons."""
    if decimals:
        return f"printf('%.{decimals}f', {expr})"
    return f"replace(format('{{:,}}', CAST(round({expr}) AS BIGINT)), ',', '.')"


def _night_label(hours) -> str:
    ordered = sorted(hours, key=lambda h: (h - 12) % 24)
    return f'{ordered[0]:02d}–{(ordered[-1] + 1) % 24:02d}'


def _solar(settings: RiskConfig) -> str:
    return ', '.join(_literal(str(v).strip().lower()) for v in settings.solar_source_types) or "''"


# ------------------------------------------------------------------ K1

def check_night_solar(engine, features, monthly, settings: RiskConfig):
    label = _night_label(settings.night_hours)
    sql = f'''
WITH found AS (
  SELECT kind, meter, period,
         -- like the other checks: 0.5 at the threshold, 1.0 at ten times the threshold
         least(1.0, 0.5 + 0.5 * greatest(night_share / (10 * {settings.night_min_share}),
                                          night_hours_positive / (10.0 * {int(settings.night_min_hours)})))
             AS score,
         'Gece {label} arası ' || night_hours_positive || ' saat veriş (aylık üretimin %'
             || {_number('night_share * 100', 1)} || ')' AS reason,
         CAST(NULL AS VARCHAR) AS peer_group
  FROM features
  WHERE kind = 'production' AND lower(trim(source_type)) IN ({_solar(settings)})
    AND (night_hours_positive >= {int(settings.night_min_hours)}
         OR night_share >= {settings.night_min_share}))
{_finding_select('K1')}'''
    return _query(engine, {'features': features}, sql), {}


# ------------------------------------------------------------------ peer statistics

# v0.1.54: peers per distribution region (an OSB / BÖLGE MÜDÜRLÜĞÜ joins the ED of its city)
REGION = "coalesce(distribution_region, reading_company_name, reading_company, '?')"


def _levels(kind_filter: str) -> list[tuple[str, list[str], str]]:
    # 22.12: Ekran 2 `region` is 'TR1' for everyone; the geographic level is the city.
    # "Bölge" in user language = okuyan kurum (dağıtım bölgesi), already the first key.
    region = f"coalesce(city, {_literal(NO_CITY)})"
    if kind_filter == 'production':
        # 21.12: land (tesisat no) and rooftop (40Z) plants have different profiles → never mixed
        klass = "coalesce(facility_class, '?')"
        return [('l1', [REGION, 'source_type', 'facility_class', region],
                 f"'bölge ' || {REGION} || ' · ' || coalesce(source_type, '?') "
                 f"|| ' · ' || {klass} || ' · ' || {region}"),
                ('l2', [REGION, 'source_type', 'facility_class'],
                 f"'bölge ' || {REGION} || ' · ' || coalesce(source_type, '?') "
                 f"|| ' · ' || {klass}"),
                ('l3', ['source_type', 'facility_class'],
                 f"'kaynak ' || coalesce(source_type, '?') || ' · ' || {klass}")]
    return [('l1', [REGION, region], f"'bölge ' || {REGION} || ' · ' || {region}"),
            ('l2', [REGION], f"'bölge ' || {REGION}"),
            ('l3', [], "'tüm tüketim tesisleri'")]


def _peer_sql(value: str, settings: RiskConfig, *, kind: str, extra_where: str = 'true',
              percentile: float | None = None) -> str:
    """CTE 'peer': base rows + chosen level stats (n, med, spread[, pct], label)."""
    levels = _levels(kind)
    base = (f"SELECT *, {value} AS x FROM features WHERE kind = {_literal(kind)} AND {value} IS NOT NULL "
            f'AND hours >= {int(settings.min_hours)} AND {extra_where}')
    parts = [f'base AS ({base})']
    for name, columns, label in levels:
        partition = ', '.join(['period'] + columns)
        pct = (f', quantile_cont(x, {percentile}) OVER (PARTITION BY {partition}) AS {name}_pct'
               if percentile is not None else '')
        parts.append(
            f'{name}_a AS (SELECT kind, meter, period, x, {label} AS {name}_label, '
            f'count(*) OVER (PARTITION BY {partition}) AS {name}_n, '
            f'median(x) OVER (PARTITION BY {partition}) AS {name}_med{pct} FROM base)')
        parts.append(
            f'{name} AS (SELECT *, median(abs(x - {name}_med)) OVER (PARTITION BY {name}_label, period) '
            f'* 1.4826 AS {name}_mad, avg(abs(x - {name}_med)) OVER (PARTITION BY {name}_label, period) '
            f'* 1.2533 AS {name}_mean FROM {name}_a)')
    joined = 'l1'
    for name, _c, _l in levels[1:]:
        joined += f' JOIN {name} USING (kind, meter, period, x)'
    choose = []
    min_peers = int(settings.min_peers)
    for field in ('label', 'n', 'med', 'mad', 'mean') + (('pct',) if percentile is not None else ()):
        cases = ' '.join(f'WHEN {name}_n >= {min_peers} THEN {name}_{field}' for name, _c, _l in levels)
        choose.append(f'CASE {cases} END AS {field}')
    parts.append(f'peer AS (SELECT kind, meter, period, x, {", ".join(choose)} FROM {joined})')
    return ',\n'.join(parts)


def _robust_z_found(value: str, settings: RiskConfig, threshold: float, reason: str, *, kind: str,
                    min_deviation: float = 0.0):
    peers = _peer_sql(value, settings, kind=kind)
    return f'''
WITH {peers},
z AS (SELECT *, CASE WHEN mad > 0 THEN (x - med) / mad WHEN mean > 0 THEN (x - med) / mean END AS z
      FROM peer WHERE n IS NOT NULL),
found AS (SELECT kind, meter, period, least(1.0, abs(z) / (2 * {threshold})) AS score,
                 {reason} AS reason, label || ' (' || n || ' tesis)' AS peer_group_full,
                 label AS peer_group, CASE WHEN med > 0 THEN x / med - 1 END AS deviation
          FROM z WHERE z IS NOT NULL AND abs(z) >= {threshold}
            AND ({float(min_deviation)} <= 0 OR (med > 0 AND abs(x / med - 1) >= {float(min_deviation)})))'''


def _skips(engine, features, value: str, settings: RiskConfig, kind: str) -> dict[str, int]:
    sql = (f"SELECT count(*) FILTER (WHERE hours < {int(settings.min_hours)}) AS az_saat, "
           f"count(*) FILTER (WHERE {value} IS NULL) AS deger_yok FROM features "
           f'WHERE kind = {_literal(kind)}')
    row = _query(engine, {'features': features}, sql).to_pylist()[0]
    return {k: int(v or 0) for k, v in row.items()}


def _merge_kinds(engine, features, settings, build) -> tuple[pa.Table, dict[str, int]]:
    tables, skips = [], {}
    for kind in ('production', 'consumption'):
        table, kind_skips = build(kind)
        tables.append(table)
        for key, value in kind_skips.items():
            skips[key] = skips.get(key, 0) + value
    return pa.concat_tables(tables), skips


# ------------------------------------------------------------------ K2

def check_peer_deviation(engine, features, monthly, settings: RiskConfig):
    def build(kind):
        value = 'capacity_factor' if kind == 'production' else 'per_kw_avg'
        name = 'Kapasite faktörü' if kind == 'production' else 'kW başına saatlik tüketim'
        reason = (f"'{name} ' || {_number('x', 3)} || ', akran grubu ' || label || ' ('"
                  f" || n || ' tesis) medyanı ' || {_number('med', 3)} || '; sapma z=' "
                  f"|| printf('%+.1f', z)")
        sql = _robust_z_found(value, settings, settings.peer_z, reason, kind=kind,
                              min_deviation=settings.k2_min_deviation) + '\n' + \
            _finding_select('K2', deviation='deviation')
        found = _query(engine, {'features': features}, sql)
        skips = _skips(engine, features, value, settings, kind)
        return found, skips
    return _merge_kinds(engine, features, settings, build)


# ------------------------------------------------------------------ K4

def check_group_deviation(engine, features, monthly, settings: RiskConfig):
    sql = f'''
WITH base AS (SELECT *, per_kw_avg AS x FROM features WHERE per_kw_avg IS NOT NULL
              AND facility_group IS NOT NULL AND hours >= {int(settings.min_hours)}),
g AS (SELECT *, count(*) OVER w AS n, median(x) OVER w AS med FROM base
      WINDOW w AS (PARTITION BY kind, period, facility_group)),
s AS (SELECT *, median(abs(x - med)) OVER w * 1.4826 AS mad, avg(abs(x - med)) OVER w * 1.2533 AS mean
      FROM g WINDOW w AS (PARTITION BY kind, period, facility_group)),
z AS (SELECT *, CASE WHEN mad > 0 THEN (x - med) / mad WHEN mean > 0 THEN (x - med) / mean END AS z
      FROM s WHERE n >= {int(settings.min_group_meters)}),
found AS (SELECT kind, meter, period, least(1.0, abs(z) / (2 * {settings.group_z})) AS score,
                 'kW başına saatlik değer ' || {_number('x', 3)} || ', VKN-grup ' || facility_group
                 || ' (' || n || ' sayaç) medyanı ' || {_number('med', 3)} || '; sapma z='
                 || printf('%+.1f', z) AS reason,
                 'VKN-grup ' || facility_group AS peer_group,
                 CASE WHEN med > 0 THEN x / med - 1 END AS deviation
          FROM z WHERE z IS NOT NULL AND abs(z) >= {settings.group_z}
            AND ({float(settings.k4_min_deviation)} <= 0
                 OR (med > 0 AND abs(x / med - 1) >= {float(settings.k4_min_deviation)})))
{_finding_select('K4', deviation='deviation')}'''
    found = _query(engine, {'features': features}, sql)
    skips = {}
    for kind in ('production', 'consumption'):
        for key, value in _skips(engine, features, 'per_kw_avg', settings, kind).items():
            skips[key] = skips.get(key, 0) + value
    return found, skips


# ------------------------------------------------------------------ K8

def check_zero_ratio(engine, features, monthly, settings: RiskConfig):
    def build(kind):
        peers = _peer_sql('zero_hour_ratio', settings, kind=kind,
                          percentile=float(settings.zero_ratio_percentile))
        threshold = f'greatest({settings.zero_ratio_min}, coalesce(pct, {settings.zero_ratio_min}))'
        sql = f'''
WITH {peers},
found AS (SELECT kind, meter, period,
                 least(1.0, x) AS score,
                 'Sıfır saat oranı %' || {_number('x * 100')} || ' (akran grubu ' || coalesce(label, '-')
                 || ' eşiği %' || {_number(f'{threshold} * 100')} || ')' AS reason,
                 label AS peer_group
          FROM peer WHERE x >= {threshold})
{_finding_select('K8')}'''
        found = _query(engine, {'features': features}, sql)
        return found, _skips(engine, features, 'zero_hour_ratio', settings, kind)
    return _merge_kinds(engine, features, settings, build)


# ------------------------------------------------------------------ K9

def _log_score(value: str, threshold: float) -> str:
    """0.5 at the threshold, 1.0 at 10× (log scale), as the other checks."""
    return f'least(1.0, 0.5 + 0.5 * log10(greatest({value}, 1) / {float(threshold)}))'


def check_power_limit(engine, features, monthly, settings: RiskConfig):
    """K9 Güç sınırı (v0.1.52). A plant cannot produce above its installed power, nor consume
    above its contract power. LÜM (Ekran 4) is clipped at the power in EPYS, Ekran 5 is raw:
    hours above the power are direct evidence in Ekran 5 (and a clipping/power mismatch in LÜM);
    hours exactly at the power are the trace of clipping (the raw value was higher).
    User, 22.12: only production is clipped. LÜM consumption equals Ekran 5, so consumption
    above the contract power is a finding in either source, and ceiling hours are production only."""
    over_h, cap_h = int(settings.k9_over_hours), int(settings.k9_cap_hours)
    power_word = "CASE WHEN kind = 'production' THEN 'Kurulu gücün' ELSE 'Sözleşme gücünün' END"
    cap_word = "'kurulu'"
    sql = f'''
WITH x AS (SELECT kind, meter, period, power_kw, peak_to_power,
                  coalesce(over_power_hours, 0) AS oh, coalesce(over_power_kwh, 0) AS ok,
                  coalesce(cap_hours, 0) AS ch
           FROM features WHERE power_kw > 0),
s AS (SELECT *, CASE WHEN oh >= {over_h} THEN {_log_score('oh', over_h)} END AS s_over,
             -- 22.12: only production is clipped in LÜM; consumption equals Ekran 5
             CASE WHEN kind = 'production' AND ch >= {cap_h} THEN {_log_score('ch', cap_h)} END AS s_cap
      FROM x),
found AS (
  SELECT kind, meter, period, greatest(coalesce(s_over, 0), coalesce(s_cap, 0)) AS score,
         concat_ws(' · ',
           CASE WHEN s_over IS NOT NULL THEN {power_word} || ' (' || {_number('power_kw')} || ' kW) üstünde '
                || oh || ' saat, fazla ' || {_number('ok')} || ' kWh, en yüksek saat gücün '
                || replace(printf('%.2f', peak_to_power), '.', ',') || ' katı'
                || CASE WHEN peak_to_power >= 100
                        THEN ' (oran çok yüksek: birim ya da güç kaydı hatası olabilir)' ELSE '' END END,
           CASE WHEN s_cap IS NOT NULL THEN ch || ' saat tam ' || {cap_word}
                || \' güçte (tavan): LÜM\'\'de kırpılmış olabilir, onaylı sayaçla (Ekran 5) karşılaştırın\' END
         ) AS reason,
         CAST(NULL AS VARCHAR) AS peer_group,
         CASE WHEN s_over IS NOT NULL THEN peak_to_power - 1 END AS deviation
  FROM s WHERE s_over IS NOT NULL OR s_cap IS NOT NULL)
{_finding_select('K9', deviation='deviation')}'''
    return _query(engine, {'features': features}, sql), {}


# ------------------------------------------------------------------ K10

def check_solar_baseline(engine, features, monthly, settings: RiskConfig):
    """K10 Güneş baz profili (v0.1.53): level or hourly shape away from the company's land plants."""
    if features is None or 'baseline_level' not in features.column_names:
        return _empty_select(engine, 'K10'), {}
    threshold = float(settings.k10_min_deviation)
    correlation = float(settings.k10_min_correlation)
    sql = f'''
WITH x AS (SELECT kind, meter, period, baseline_level AS lv, baseline_corr AS cr, baseline_ref AS nref,
                  baseline_scope AS sc
           FROM features WHERE kind = 'production' AND baseline_level IS NOT NULL
             AND lower(trim(source_type)) IN ({_solar(settings)})),
s AS (SELECT *, CASE WHEN abs(lv - 1) >= {threshold} THEN least(1.0, 0.5 * abs(lv - 1) / {threshold}) END AS s_lv,
             CASE WHEN cr < {correlation} THEN least(1.0, 0.5 + 0.5 * ({correlation} - greatest(cr, 0))
                                                     / {correlation}) END AS s_cr
      FROM x),
found AS (
  SELECT kind, meter, period, greatest(coalesce(s_lv, 0), coalesce(s_cr, 0)) AS score,
         CASE WHEN starts_with(sc, 'Türkiye') THEN 'Türkiye geneli' ELSE 'Bölge' END || ' '
           || split_part(sc, ' · ', 2) || ' profiline göre (' || nref || ' santral): kW başına üretim %'
           || printf('%+.0f', (lv - 1) * 100)
           || ', saatlik biçim benzerliği ' || coalesce(replace(printf('%.2f', cr), '.', ','), '-') AS reason,
         'baz: ' || sc AS peer_group,
         lv - 1 AS deviation
  FROM s WHERE s_lv IS NOT NULL OR s_cr IS NOT NULL)
{_finding_select('K10', deviation='deviation')}'''
    return _query(engine, {'features': features}, sql), {}


def _empty_select(engine, check: str):
    return _query(engine, {}, 'WITH found AS (SELECT NULL AS kind, NULL AS meter, NULL AS period, '
                  'NULL AS score, NULL AS reason, NULL AS peer_group WHERE false)\n' + _finding_select(check))


# ------------------------------------------------------------------ K3

def check_jumps(engine, features, monthly, settings: RiskConfig):
    up, down, floor = 1 + settings.jump_up_ratio, 1 - settings.jump_down_ratio, settings.jump_floor_kwh
    sql = f'''
WITH m AS (SELECT kind, meter, period, total_kwh,
                  strptime(period || '-01', '%Y-%m-%d') AS d FROM monthly),
targets AS (SELECT DISTINCT kind, meter, period FROM features),
pairs AS (
  SELECT c.kind, c.meter, c.period, c.total_kwh AS cur, p.total_kwh AS prev, 'Önceki aya göre' AS what
  FROM m c JOIN m p ON p.kind = c.kind AND p.meter = c.meter AND p.d = c.d - INTERVAL 1 MONTH
  UNION ALL
  SELECT c.kind, c.meter, c.period, c.total_kwh, p.total_kwh, 'Geçen yılın aynı ayına göre'
  FROM m c JOIN m p ON p.kind = c.kind AND p.meter = c.meter AND p.d = c.d - INTERVAL 12 MONTH),
r AS (SELECT *, cur / prev AS ratio FROM pairs
      WHERE prev > 0 AND greatest(prev, cur) >= {floor}),
hit AS (SELECT r.*, least(1.0, abs(ln(greatest(ratio, 1e-9))) / (2 * ln({up}))) AS score,
               what || ' %' || printf('%+d', CAST(round((ratio - 1) * 100) AS BIGINT)) || ' ('
               || {_number('prev')} || ' → ' || {_number('cur')} || ' kWh)' AS reason
        FROM r JOIN targets USING (kind, meter, period)
        WHERE ratio >= {up} OR ratio <= {down}),
found AS (SELECT kind, meter, period, max(score) AS score,
                 string_agg(reason, ' · ' ORDER BY score DESC) AS reason,
                 CAST(NULL AS VARCHAR) AS peer_group
          FROM hit GROUP BY kind, meter, period)
{_finding_select('K3')}'''
    return _query(engine, {'features': features, 'monthly': monthly}, sql), {}


# ------------------------------------------------------------------ K7

def check_company_counts(engine, features, monthly, settings: RiskConfig):
    sql = f'''
WITH c AS (SELECT kind, reading_company AS company, period, strptime(period || '-01', '%Y-%m-%d') AS d,
                  count(DISTINCT meter) AS meters, count(DISTINCT facility_group) AS groups
           FROM monthly WHERE reading_company IS NOT NULL GROUP BY ALL),
targets AS (SELECT DISTINCT kind, period FROM features),
pairs AS (SELECT c.kind, c.company, c.period, p.meters AS prev_m, c.meters AS cur_m,
                 p.groups AS prev_g, c.groups AS cur_g
          FROM c JOIN c p ON p.kind = c.kind AND p.company = c.company
               AND p.d = c.d - INTERVAL 1 MONTH
          JOIN targets t ON t.kind = c.kind AND t.period = c.period),
hit AS (SELECT *, abs(cur_m - prev_m) AS dm, abs(cur_g - prev_g) AS dg FROM pairs),
found AS (SELECT kind, company AS meter, period,
                 least(1.0, greatest(dm / greatest(prev_m, 1), dg / greatest(prev_g, 1))) AS score,
                 'Sayaç sayısı ' || prev_m || ' → ' || cur_m || ' (%'
                 || printf('%+d', CAST(round((cur_m - prev_m) * 100.0 / greatest(prev_m, 1)) AS BIGINT))
                 || '), VKN-grup sayısı ' || prev_g || ' → ' || cur_g AS reason,
                 'kurum ' || company AS peer_group
          FROM hit
          WHERE dm >= {int(settings.count_jump_min)} OR dg >= {int(settings.count_jump_min)}
             OR (prev_m >= 20 AND dm * 1.0 / prev_m >= {settings.count_jump_ratio})
             OR (prev_g >= 20 AND dg * 1.0 / prev_g >= {settings.count_jump_ratio}))
{_finding_select('K7')}'''
    return _query(engine, {'features': features, 'monthly': monthly}, sql), {}


CHECKS: dict[str, tuple[str, Callable]] = {
    'K1': ('Gece güneş üretimi', check_night_solar),
    'K2': ('Akran sapması', check_peer_deviation),
    'K3': ('Dönemsel sıçrama', check_jumps),
    'K4': ('Grup içi sapma', check_group_deviation),
    'K7': ('Kurum bazında sayı sıçraması', check_company_counts),
    'K8': ('Sıfır saat oranı', check_zero_ratio),
    'K9': ('Güç sınırı', check_power_limit),
    'K10': ('Güneş baz profili', check_solar_baseline),
}


def run_checks(engine, features: pa.Table, monthly: pa.Table, settings: RiskConfig,
               checks=None) -> tuple[pa.Table, dict[str, dict[str, int]]]:
    tables, skips = [], {}
    for key in checks or CHECKS:
        table, check_skips = CHECKS[key][1](engine, features, monthly, settings)
        tables.append(table)
        skips[key] = check_skips
    return pa.concat_tables(tables), skips
