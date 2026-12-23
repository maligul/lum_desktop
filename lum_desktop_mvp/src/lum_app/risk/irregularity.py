"""K5 — irregularity similarity (v0.1.51, spec §6; flow from the user, 21.12).

Irregularity is monthly, keyed by VKN + Grup No (sometimes the meter itself).

1. ``irregular_meters``: Ekran 1 *Usulsüzlük* rows → the group's meters, taken from the
   feature pool (Ekran 1 group key of any analysed month), or the meter named in the row.
2. ``check_irregularity_similarity``: for each meter-month with earlier months in the pool,
   a change vector *during vs before* (mean of up to ``k5_before_months`` earlier months):

   * log-ratio of mean hourly value and of the peak (with constant power these equal the
     capacity-factor and per-kW ratios, and they also work for meters without power);
   * difference of zero-hour share, night share and coefficient of variation.

   Each dimension is scaled by the population's robust spread (signatures are too few to
   give a stable scale). Irregular meter-months are the *signatures*; every other meter-month
   of a scored period is compared with them by the mean distance to its ``k5_neighbors``
   nearest signatures (RMS over dimensions): similarity = 1 / (1 + distance). Rows and
   signatures whose change is not meaningful (RMS z < ``MIN_CHANGE``) are not compared — an
   unchanged meter would otherwise look like every unchanged irregular one.
"""
from __future__ import annotations

import math

import numpy as np
import pyarrow as pa

from lum_app.config import RiskConfig
from lum_app.risk.checks import FINDING_COLUMNS, _literal, _query
from lum_app.risk.features import _arrow, _lease, _meter, _null, _Source

IRREGULAR_COLUMNS = ('kind', 'meter', 'period', 'vkn', 'group_no', 'irregularity_type')
DIMENSIONS = ('d_avg', 'd_max', 'd_zero', 'd_night', 'd_cv')
MIN_CHANGE = 1.0          # RMS robust z: below this the change is ordinary month-to-month noise
LOG_LIMIT = 5.0           # |log ratio| cap (a month at 0 would otherwise be -inf)
EPSILON = 0.001           # kWh, added before the log ratio
CHUNK = 2000


def combine(features: pa.Table, history: pa.Table | None) -> pa.Table:
    """Scored months + lookback months in one table.

    Columns can differ in type between months (a month without Ekran 2 gives a null-typed
    ``city``), so the tables are promoted, never cast to one side's schema.
    """
    if history is None or not history.num_rows:
        return features
    if features is None or not features.num_rows:
        return history
    return pa.concat_tables([features, history], promote_options='permissive')


def _empty_irregular() -> pa.Table:
    return pa.table({c: pa.array([], pa.string()) for c in IRREGULAR_COLUMNS})


def irregular_meters(periods, pool: pa.Table, *, run_catalog, engine, config, snapshot, common_fields,
                     layout, cancel=None, lease: bool = True) -> tuple[pa.Table, dict]:
    """(kind, meter, period, vkn, group_no, irregularity_type) for the irregularity records."""
    periods = tuple(p for p in sorted(set(periods))
                    if run_catalog.list_runs(group='monthly_summary', period=p))
    stats = {'records': 0, 'groups_without_meter': 0}
    source = _Source(('monthly_summary', 'irregularity'), periods, run_catalog, engine, config, snapshot,
                     common_fields)
    period = source.key('period_month') if source.ok else None
    if not periods or not source.ok or period is None or pool is None:
        return _empty_irregular(), stats
    meter, _ = _meter(source)
    group = source.key('facility_group')
    kind_type = source.column('irregularityType')
    records = f'''SELECT row_number() OVER () AS rid, CAST({period} AS VARCHAR) AS period,
       CAST({meter} AS VARCHAR) AS meter, CAST({_null(group)} AS VARCHAR) AS facility_group,
       CAST({_null(source.key('vkn'))} AS VARCHAR) AS vkn,
       CAST({_null(kind_type)} AS VARCHAR) AS irregularity_type
FROM ({source.sql}) AS src'''
    with _lease(layout, source.run_ids, lease):
        rows = _arrow(engine, records, cancel)
    stats['records'] = rows.num_rows
    sql = '''
WITH members AS (SELECT DISTINCT kind, meter, facility_group FROM pool),
direct AS (SELECT r.rid, m.kind, r.meter, r.period, r.vkn, r.facility_group, r.irregularity_type
           FROM rows r JOIN (SELECT DISTINCT kind, meter FROM members) m ON m.meter = r.meter
           WHERE r.meter IS NOT NULL),
grouped AS (SELECT r.rid, m.kind, m.meter, r.period, r.vkn, r.facility_group, r.irregularity_type
            FROM rows r JOIN members m ON m.facility_group = r.facility_group
            WHERE r.meter IS NULL AND r.facility_group IS NOT NULL),
found AS (SELECT * FROM direct UNION ALL SELECT * FROM grouped)
SELECT kind, meter, period, any_value(vkn) AS vkn,
       any_value(NULLIF(split_part(facility_group, '|', 2), '')) AS group_no,
       string_agg(DISTINCT irregularity_type, ', ') AS irregularity_type,
       (SELECT count(*) FROM rows WHERE rid NOT IN (SELECT rid FROM found)) AS _missing
FROM found GROUP BY kind, meter, period ORDER BY kind, meter, period'''
    table = _query(engine, {'rows': rows, 'pool': pool.select(['kind', 'meter', 'facility_group'])}, sql)
    if table.num_rows:
        stats['groups_without_meter'] = int(table.column('_missing')[0].as_py() or 0)
    else:
        stats['groups_without_meter'] = rows.num_rows
    return table.select(list(IRREGULAR_COLUMNS)).cast(
        pa.schema([(c, pa.string()) for c in IRREGULAR_COLUMNS])), stats


# ------------------------------------------------------------------ change vectors

def _deltas(engine, features: pa.Table, history: pa.Table, settings: RiskConfig) -> pa.Table:
    wanted = ['kind', 'meter', 'period', 'avg_kwh', 'max_kwh', 'zero_hour_ratio', 'night_share', 'cv']
    pool = combine(features.select(wanted), history.select(wanted) if history is not None else None)
    scored = sorted(set(features.column('period').to_pylist()))
    months = int(settings.k5_before_months)
    lr = (lambda now, before: f'greatest(-{LOG_LIMIT}, least({LOG_LIMIT}, '
                              f'ln((coalesce({now}, 0) + {EPSILON}) / (coalesce({before}, 0) + {EPSILON}))))')
    sql = f'''
WITH pool AS (SELECT * FROM pool),
pairs AS (
  SELECT d.kind, d.meter, d.period, count(*) AS before_months,
         any_value(d.avg_kwh) AS avg_now, avg(b.avg_kwh) AS avg_before,
         any_value(d.max_kwh) AS max_now, avg(b.max_kwh) AS max_before,
         any_value(d.zero_hour_ratio) AS zero_now, avg(b.zero_hour_ratio) AS zero_before,
         any_value(d.night_share) AS night_now, avg(b.night_share) AS night_before,
         any_value(d.cv) AS cv_now, avg(b.cv) AS cv_before
  FROM pool d JOIN pool b ON b.kind = d.kind AND b.meter = d.meter AND b.period < d.period
   AND b.period >= strftime(strptime(d.period || '-01', '%Y-%m-%d') - INTERVAL {months} MONTH, '%Y-%m')
  GROUP BY d.kind, d.meter, d.period)
SELECT kind, meter, period, before_months, avg_now, avg_before,
       {lr('avg_now', 'avg_before')} AS d_avg, {lr('max_now', 'max_before')} AS d_max,
       coalesce(zero_now, 0) - coalesce(zero_before, 0) AS d_zero,
       coalesce(night_now, 0) - coalesce(night_before, 0) AS d_night,
       coalesce(cv_now, 0) - coalesce(cv_before, 0) AS d_cv,
       period IN ({', '.join(_literal(p) for p in scored) or "''"}) AS scored
FROM pairs ORDER BY kind, meter, period'''
    return _query(engine, {'pool': pool}, sql)


def _scale(values: np.ndarray) -> np.ndarray:
    """Robust spread per column: 1.4826·MAD, else 1.2533·mean abs deviation, else 1."""
    median = np.median(values, axis=0)
    mad = 1.4826 * np.median(np.abs(values - median), axis=0)
    mean_dev = 1.2533 * np.mean(np.abs(values - median), axis=0)
    return np.where(mad > 1e-12, mad, np.where(mean_dev > 1e-12, mean_dev, 1.0))


def _turkish(number: float, decimals: int) -> str:
    return f'{number:+.{decimals}f}'.replace('.', ',')


def _describe(dimension: str, value: float) -> str:
    if dimension == 'd_avg':
        return f'ortalama saatlik %{(math.exp(value) - 1) * 100:+.0f}'
    if dimension == 'd_max':
        return f'tepe %{(math.exp(value) - 1) * 100:+.0f}'
    if dimension == 'd_zero':
        return f'sıfır saat {_turkish(value * 100, 1)} puan'
    if dimension == 'd_night':
        return f'gece payı {_turkish(value * 100, 1)} puan'
    return f'değişkenlik (cv) {_turkish(value, 2)}'


def _empty_findings() -> pa.Table:
    types = {'score': pa.float64(), 'triggered': pa.bool_(), 'deviation': pa.float64()}
    return pa.table({c: pa.array([], types.get(c, pa.string())) for c in FINDING_COLUMNS})


def check_irregularity_similarity(engine, features: pa.Table, history: pa.Table, irregular: pa.Table,
                                  settings: RiskConfig) -> tuple[pa.Table, dict, dict]:
    """K5 findings for scored meter-months similar to the irregular groups' change."""
    skips: dict = {'öncesi_yok': 0, 'anlamsız_değişim': 0}
    info: dict = {'signatures': {}, 'candidates': {}}
    if features is None or not features.num_rows or irregular is None or not irregular.num_rows:
        return _empty_findings(), skips, info
    deltas = _deltas(engine, features, history, settings).to_pydict()
    marked = {(k, m, p): i for i, (k, m, p) in enumerate(zip(
        irregular.column('kind').to_pylist(), irregular.column('meter').to_pylist(),
        irregular.column('period').to_pylist()))}
    irregular_rows = irregular.to_pylist()
    flagged_meters = {(k, m) for k, m, _p in marked}
    index = {(k, m, p): i for i, (k, m, p) in enumerate(zip(deltas['kind'], deltas['meter'], deltas['period']))}
    skips['öncesi_yok'] = sum(1 for key in marked if key not in index)
    vectors = np.column_stack([np.asarray(deltas[d], dtype=float) for d in DIMENSIONS]) \
        if deltas['kind'] else np.zeros((0, len(DIMENSIONS)))
    results: list[dict] = []
    for kind in sorted(set(deltas['kind'])):
        rows = [i for i, k in enumerate(deltas['kind']) if k == kind]
        block = vectors[rows]
        scale = _scale(block)
        z = (block - np.median(block, axis=0)) / scale
        change = np.sqrt(np.mean(z ** 2, axis=1))
        signatures, candidates = [], []
        for position, row in enumerate(rows):
            key = (kind, deltas['meter'][row], deltas['period'][row])
            if key in marked:
                if change[position] >= MIN_CHANGE:
                    signatures.append(position)
                else:
                    skips['anlamsız_değişim'] += 1
            elif (kind, key[1]) not in flagged_meters and deltas['scored'][row] \
                    and change[position] >= MIN_CHANGE:
                candidates.append(position)
        info['signatures'][kind] = len(signatures)
        info['candidates'][kind] = len(candidates)
        if len(signatures) < int(settings.k5_min_signatures):
            skips.setdefault('yetersiz_örnek', {})[kind] = len(signatures)
            continue
        if not candidates:
            continue
        reference = z[signatures]
        k = min(int(settings.k5_neighbors), len(signatures))
        threshold = float(settings.k5_similarity_min)
        for start in range(0, len(candidates), CHUNK):
            chunk = candidates[start:start + CHUNK]
            distance = np.sqrt(np.mean((z[chunk][:, None, :] - reference[None, :, :]) ** 2, axis=2))
            nearest = np.argsort(distance, axis=1)[:, :k]
            mean = np.take_along_axis(distance, nearest, axis=1).mean(axis=1)
            similarity = 1.0 / (1.0 + mean)
            for offset in np.nonzero(similarity >= threshold)[0]:
                position = chunk[offset]
                row = rows[position]
                closest = rows[signatures[int(nearest[offset, 0])]]
                source = irregular_rows[marked[(kind, deltas['meter'][closest], deltas['period'][closest])]]
                top = np.argsort(-np.abs(z[position]))[:2]
                changes = ', '.join(_describe(DIMENSIONS[d], float(block[position, d])) for d in top)
                score = 0.5 + 0.5 * (float(similarity[offset]) - threshold) / (1 - threshold)
                results.append({
                    'kind': kind, 'meter': deltas['meter'][row], 'period': deltas['period'][row],
                    'check': 'K5', 'score': min(1.0, score), 'triggered': True,
                    'reason': (f"Usulsüz gruplara benzer değişim (en yakın: VKN {source['vkn'] or '?'}"
                               f"/{source['group_no'] or '?'}, {source['irregularity_type'] or '?'}, "
                               f"{source['period']}): {changes}"),
                    'peer_group': f'{len(signatures)} usulsüz örnek', 'deviation': None})
    if not results:
        return _empty_findings(), skips, info
    results.sort(key=lambda r: (r['kind'], r['meter'], r['period']))
    table = pa.table({c: [r[c] for r in results] for c in FINDING_COLUMNS})
    return table.cast(_empty_findings().schema), skips, info
