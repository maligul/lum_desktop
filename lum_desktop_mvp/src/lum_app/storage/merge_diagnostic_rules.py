"""Read-only aggregate diagnostics that reproduce the merged view's exact predicate."""
from __future__ import annotations

from typing import Any

import duckdb

from lum_app.storage.query import QueryEngine, merge_exact_predicate, quote_identifier


def build_unmatched_sql(
    summary_sql: str,
    meter_sql: str,
    *,
    summary_meter_id: str,
    meter_meter_id: str,
) -> str:
    """Preserve every unmatched summary row (even physically identical duplicates)."""
    predicate = merge_exact_predicate(summary_meter_id, meter_meter_id)
    return (
        f"SELECT s.* FROM ({summary_sql}) AS s WHERE NOT EXISTS "
        f"(SELECT 1 FROM ({meter_sql}) AS m WHERE {predicate})"
    )


def measure_baseline(
    engine: QueryEngine,
    connection: duckdb.DuckDBPyConnection,
    *,
    summary_sql: str,
    meter_sql: str,
    summary_meter_id: str,
    meter_meter_id: str,
) -> dict[str, int]:
    """Count original LEFT JOIN, then separately measure row-level multiplicities.

    Group counts are weighted by source rows: matching 2 summary and 3 meter
    versions yields 2 matched summary rows but 6 joined rows, not 1 match.
    """
    merged = engine.merged_source(
        summary_sql, meter_sql,
        summary_meter_id=summary_meter_id, meter_meter_id=meter_meter_id,
    )
    merged_result_rows = int(
        connection.execute(f"SELECT COUNT(*) FROM ({merged}) AS existing_join").fetchone()[0]
    )
    summary_key = quote_identifier(summary_meter_id)
    meter_key = quote_identifier(meter_meter_id)
    sql = f"""
        WITH s_groups AS (
            SELECT CAST(s.{summary_key} AS VARCHAR) AS key_value,
                   CAST(s._lum_period AS VARCHAR) AS period_value,
                   COUNT(*) AS qty
            FROM ({summary_sql}) AS s
            GROUP BY 1, 2
        ), m_groups AS (
            SELECT CAST(m.{meter_key} AS VARCHAR) AS key_value,
                   CAST(m._lum_period AS VARCHAR) AS period_value,
                   COUNT(*) AS qty
            FROM ({meter_sql}) AS m
            GROUP BY 1, 2
        ), joined AS (
            SELECT s_groups.qty AS sn, COALESCE(m_groups.qty, 0) AS mn
            FROM s_groups LEFT JOIN m_groups
                ON s_groups.key_value = m_groups.key_value
               AND s_groups.period_value = m_groups.period_value
        )
        SELECT
            (SELECT COALESCE(SUM(qty), 0) FROM s_groups),
            (SELECT COALESCE(SUM(qty), 0) FROM m_groups),
            (SELECT COALESCE(SUM(sn), 0) FROM joined WHERE mn > 0),
            (SELECT COALESCE(SUM(sn), 0) FROM joined WHERE mn = 0),
            (SELECT COALESCE(SUM(sn), 0) FROM joined WHERE mn > 1),
            (SELECT COUNT(*) FROM s_groups WHERE qty > 1),
            (SELECT COUNT(*) FROM m_groups WHERE qty > 1),
            (SELECT COALESCE(SUM(qty), 0) FROM s_groups WHERE key_value IS NULL),
            (SELECT COALESCE(SUM(qty), 0) FROM m_groups WHERE key_value IS NULL),
            (SELECT COALESCE(SUM(qty), 0) FROM s_groups WHERE period_value IS NULL),
            (SELECT COALESCE(SUM(qty), 0) FROM m_groups WHERE period_value IS NULL)
    """
    row = connection.execute(sql).fetchone()
    names = (
        "summary_rows", "meter_rows", "matched_summary_rows", "unmatched_summary_rows",
        "multi_meter_summary_rows", "summary_duplicate_key_groups",
        "meter_duplicate_key_groups", "null_summary_key_rows", "null_meter_key_rows",
        "null_summary_period_rows", "null_meter_period_rows",
    )
    results = {name: int(value) for name, value in zip(names, row, strict=True)}
    results["merged_result_rows"] = merged_result_rows
    results["fanout_extra_rows"] = merged_result_rows - results["summary_rows"]
    return results


def _str_column(alias: str, column: str | None) -> str:
    return f"CAST({alias}.{quote_identifier(column)} AS VARCHAR)" if column else "NULL"


def _ascii_trim(expression: str) -> str:
    return f"TRIM({expression})"


def _invisible_strip(expression: str) -> str:
    return (
        f"REPLACE(REPLACE(REPLACE({expression}, CHR(160), ''), "
        "CHR(8203), ''), CHR(65279), '')"
    )


def _numeric_string(expression: str) -> str:
    # Treat arbitrarily long digit identifiers as strings, never as floating point.
    return (
        f"CASE WHEN REGEXP_FULL_MATCH({expression}, '[0-9]+') "
        f"THEN NULLIF(LTRIM({expression}, '0'), '') ELSE NULL END"
    )


def _period_month(expression: str) -> str:
    return (
        f"CASE WHEN REGEXP_MATCHES({expression}, "
        "'^[0-9]{4}-(0[1-9]|1[0-2])($|[-T ])') "
        f"THEN SUBSTR({expression}, 1, 7) ELSE NULL END"
    )


def _eic_numeric(expression: str) -> str:
    """Text equivalent of meter_id_from_eic's 40Z/[4:-1]/lstrip('0')."""
    value = f"TRIM({expression})"
    digits = f"SUBSTR({value}, 5, LENGTH({value}) - 5)"
    return (
        f"CASE WHEN SUBSTR({value}, 1, 3) = '40Z' AND LENGTH({value}) >= 6 "
        f"AND REGEXP_FULL_MATCH({digits}, '[0-9]+') "
        f"THEN NULLIF(LTRIM({digits}, '0'), '') ELSE NULL END"
    )


def _first_present(names: set[str], choices: tuple[str, ...], exclude: str) -> str | None:
    return next((name for name in choices if name in names and name != exclude), None)


def build_hypothesis_details_sql(
    engine: QueryEngine,
    *,
    summary_sql: str,
    meter_sql: str,
    unmatched_sql: str,
    summary_meter_id: str,
    meter_meter_id: str,
    raw_meter_sql: str | None = None,
    alternative_columns: tuple[str, ...] = ('uniqueId', 'eic'),
) -> str:
    """Return exactly one annotated row per originally unmatched summary row.

    Candidate-only SQL: no transformation is ever fed back into merged_source().
    Any overlapping or multiple candidate patterns are conservatively ambiguous.
    """
    s_names = {col.name for col in engine.columns(summary_sql)}
    m_names = {col.name for col in engine.columns(meter_sql)}
    options = tuple(dict.fromkeys((*alternative_columns, 'uniqueId', 'eic')))
    s_alt = _first_present(s_names, options, summary_meter_id)
    m_alt = _first_present(m_names, options, meter_meter_id)
    s_eic = _first_present(s_names, options, summary_meter_id)
    m_eic = _first_present(m_names, options, meter_meter_id)
    raw_eligible = False
    if raw_meter_sql is not None:
        raw_names = {col.name for col in engine.columns(raw_meter_sql)}
        raw_eligible = meter_meter_id in raw_names and "_lum_period" in raw_names

    ctes: list[str] = [
        "u AS (SELECT ROW_NUMBER() OVER () AS _lum_diag_row, "
        f"{_str_column('s', summary_meter_id)} AS key_value, "
        "CAST(s._lum_period AS VARCHAR) AS period_value, "
        f"{_str_column('s', '_lum_source_id' if '_lum_source_id' in s_names else None)} AS source_id, "
        f"{_str_column('s', s_alt)} AS alt_value, "
        f"{_str_column('s', s_eic)} AS eic_value "
        f"FROM ({unmatched_sql}) AS s)",
        "m AS (SELECT "
        f"{_str_column('m', meter_meter_id)} AS key_value, "
        "CAST(m._lum_period AS VARCHAR) AS period_value, "
        f"{_str_column('m', m_alt)} AS alt_value, "
        f"{_str_column('m', m_eic)} AS eic_value "
        f"FROM ({meter_sql}) AS m)",
    ]
    joins: list[str] = []
    candidate_exprs: dict[str, str] = {}
    candidate_dists: dict[str, str] = {}

    def grouped(
        name: str,
        *,
        meter_expr: str,
        user_expr: str,
        meter_period: str = 'm.period_value',
        user_period: str = 'u.period_value',
        meter_source: str = 'm',
    ) -> None:
        ctes.append(
            f"g_{name} AS (SELECT {meter_expr} AS k, {meter_period} AS p, "
            f"COUNT(*) AS n, COUNT(DISTINCT {meter_source}.key_value) AS distinct_keys "
            f"FROM {meter_source} GROUP BY 1, 2)"
        )
        joins.append(
            f"LEFT JOIN g_{name} AS j_{name} ON "
            f"j_{name}.k = {user_expr} AND j_{name}.p = {user_period}"
        )
        candidate_exprs[name] = f"COALESCE(j_{name}.n, 0)"
        candidate_dists[name] = f"COALESCE(j_{name}.distinct_keys, 0)"

    grouped('trim_ascii', meter_expr=_ascii_trim('m.key_value'),
            user_expr=_ascii_trim('u.key_value'))
    grouped('casefold', meter_expr='LOWER(m.key_value)', user_expr='LOWER(u.key_value)')
    grouped('invisible_char', meter_expr=_invisible_strip('m.key_value'),
            user_expr=_invisible_strip('u.key_value'))
    grouped('leading_zero_or_type', meter_expr=_numeric_string('m.key_value'),
            user_expr=_numeric_string('u.key_value'))
    grouped('period_month', meter_expr='m.key_value', user_expr='u.key_value',
            meter_period=_period_month('m.period_value'),
            user_period=_period_month('u.period_value'))
    # Alternative fields can be absent. Set unmatched candidates to zero in that case.
    if s_alt:
        grouped('alternative_summary', meter_expr='m.key_value', user_expr='u.alt_value')
    if m_alt:
        grouped('alternative_meter', meter_expr='m.alt_value', user_expr='u.key_value')
    if s_eic:
        grouped('eic_summary', meter_expr=_numeric_string('m.key_value'),
                user_expr=_eic_numeric('u.eic_value'))
    if m_eic:
        grouped('eic_meter', meter_expr=_eic_numeric('m.eic_value'),
                user_expr=_numeric_string('u.key_value'))
    if raw_eligible:
        ctes.append(
            'raw_scan AS (SELECT '
            f'{_str_column("r", meter_meter_id)} AS key_value, '
            'CAST(r._lum_period AS VARCHAR) AS period_value '
            f'FROM ({raw_meter_sql}) AS r)'
        )
        grouped('source_filter', meter_expr='raw_scan.key_value',
                user_expr='u.key_value', meter_source='raw_scan',
                meter_period='raw_scan.period_value')

    # A match on identifier in the meter table but NOT on exact (key, period)
    # is a period candidate, not an assertion that the period was wrong.
    ctes.append('g_period_mismatch AS (SELECT m.key_value AS k, COUNT(*) AS n '
                'FROM m WHERE m.period_value IS NOT NULL GROUP BY 1)')
    joins.append('LEFT JOIN g_period_mismatch AS j_period_mismatch '
                 'ON j_period_mismatch.k = u.key_value')
    candidate_exprs['period_mismatch'] = 'COALESCE(j_period_mismatch.n, 0)'
    candidate_dists['period_mismatch'] = 'CASE WHEN j_period_mismatch.n > 0 THEN 1 ELSE 0 END'

    # Combine disjoint normalization families while retaining flag information.
    families: dict[str, tuple[str, ...]] = {
        'trim_ascii': ('trim_ascii',),
        'casefold': ('casefold',),
        'invisible_char': ('invisible_char',),
        'leading_zero_or_type': ('leading_zero_or_type',),
        'period_month': ('period_month',),
        'eic_40z': ('eic_summary','eic_meter'),
        'alternative_id_column': ('alternative_summary','alternative_meter'),
        'source_filter': ('source_filter',),
        'period_mismatch': ('period_mismatch',),
    }
    display_exprs: list[str] = [
        'u._lum_diag_row AS diagnostic_row',
        'u.key_value AS raw_summary_meter_id',
        'u.period_value AS raw_summary_period',
        'u.source_id AS _lum_source_id',
        'u.alt_value AS raw_alternative_id',
    ]
    flag_names: list[str] = []
    duplicate_conditions: list[str] = []
    for name, sources in families.items():
        active = [key for key in sources if key in candidate_exprs]
        count = ' + '.join(candidate_exprs[key] for key in active) if active else '0'
        distinct = ' + '.join(candidate_dists[key] for key in active) if active else '0'
        display_exprs.append(f'({count}) AS {name}_candidate_rows')
        display_exprs.append(f'({distinct}) AS {name}_distinct_key_upper_bound')
        display_exprs.append(f'CASE WHEN ({count}) > 0 THEN 1 ELSE 0 END AS {name}_flag')
        flag_names.append(f'{name}_flag')
        duplicate_conditions.extend(f'{candidate_exprs[k]} > 1' for k in active)
    display_exprs.append('CASE WHEN u.key_value IS NULL OR u.period_value IS NULL '
                         'THEN 1 ELSE 0 END AS null_key_flag')
    display_exprs.append(
        f"CASE WHEN {' OR '.join(duplicate_conditions) if duplicate_conditions else 'FALSE'} "
        'THEN 1 ELSE 0 END AS duplicate_or_version_flag'
    )
    display_exprs.append(f'{1 if s_eic or m_eic else 0} AS eic_40z_applicable')
    display_exprs.append(f'{1 if s_alt or m_alt else 0} AS alternative_id_column_applicable')
    display_exprs.append(f'{1 if raw_eligible else 0} AS source_filter_applicable')
    flag_sum = ' + '.join(flag_names)
    ctes.append(
        'observations AS (SELECT '
        + ', '.join(display_exprs) + ' FROM u '
        + ' '.join(joins) + ')'
    )
    ctes.append(
        'classified AS (SELECT observations.*, '
        f'({flag_sum}) AS candidate_family_count, '
        'CASE WHEN null_key_flag = 1 THEN 0 '
        f'WHEN duplicate_or_version_flag = 1 OR ({flag_sum}) > 1 THEN 1 '
        'ELSE 0 END AS ambiguous_flag '
        'FROM observations)'
    )
    return (
        'WITH '
        + ',\n'.join(ctes)
        + "\nSELECT classified.*, CASE "
        "WHEN null_key_flag = 1 THEN 'null_key' "
        "WHEN ambiguous_flag = 1 THEN 'ambiguous' "
        "WHEN candidate_family_count > 0 THEN 'candidate_only' "
        "ELSE 'unexplained' END AS classification "
        'FROM classified'
    )


def summarize_hypotheses(
    connection: duckdb.DuckDBPyConnection,
    details_sql: str,
) -> dict[str, int]:
    """Count per-hypothesis flags; overlaps deliberately NOT summed as partition."""
    flags = (
        'trim_ascii', 'casefold', 'invisible_char', 'leading_zero_or_type',
        'period_month', 'eic_40z', 'alternative_id_column', 'source_filter',
        'period_mismatch', 'null_key', 'duplicate_or_version', 'ambiguous',
    )
    expressions = ['COUNT(*)']
    expressions.extend(
        f'COALESCE(SUM({name}_flag), 0)' for name in flags
    )
    expressions.extend([
        'COALESCE(SUM(CASE WHEN candidate_family_count > 1 THEN 1 ELSE 0 END), 0)',
        "COALESCE(SUM(CASE WHEN classification = 'candidate_only' THEN 1 ELSE 0 END), 0)",
        "COALESCE(SUM(CASE WHEN classification = 'unexplained' THEN 1 ELSE 0 END), 0)",
    ])
    row = connection.execute(
        'SELECT ' + ', '.join(expressions) + f' FROM ({details_sql}) AS details'
    ).fetchone()
    names = (
        'unmatched_rows', *(f'{name}_rows' for name in flags),
        'overlapping_hypotheses_rows', 'candidate_only_rows', 'unexplained_rows',
    )
    return {name: int(value) for name, value in zip(names, row, strict=True)}
