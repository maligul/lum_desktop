"""Non-destructive meter-ID fallback for legacy monthly-summary Parquet rows.

Only missing summary meter IDs may be derived from valid 40Z EIC fields.
The original files are never altered.  Keep the 40Z/[4:-1]/leading-zero
rule aligned with :func:`lum_app.etl.helpers.meter_id_from_eic`.
"""
from __future__ import annotations

from collections.abc import Sequence


def _identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _eic_meter_sql(column: str) -> str:
    text = f'TRIM(CAST(s.{_identifier(column)} AS VARCHAR))'
    middle = f'SUBSTR({text}, 5, LENGTH({text}) - 5)'
    return (
        f"CASE WHEN SUBSTR({text}, 1, 3) = '40Z' "
        f'AND LENGTH({text}) >= 6 '
        f"AND REGEXP_FULL_MATCH({middle}, '[0-9]+') "
        f"THEN NULLIF(LTRIM({middle}, '0'), '') ELSE NULL END"
    )


def build_summary_meter_projection(
    source_sql: str,
    columns: Sequence[str],
    *,
    meter_column: str,
    eic_columns: Sequence[str],
) -> str:
    """Return a query with exactly one derived meter-ID column, if possible.

    The presence of an explicit nonempty meter ID takes precedence. Every
    fallback candidate is checked against the project's strict EIC rule; an
    invalid code cannot be mistaken for a meter number.  Alternate EIC
    columns support older summary runs saved under a different column name.
    """
    original_names = tuple(columns)
    available = set(original_names)
    candidates = list(dict.fromkeys(item for item in eic_columns if item in available))
    if not candidates:
        return source_sql
    derived = (
        _eic_meter_sql(candidates[0]) if len(candidates) == 1
        else 'COALESCE(' + ', '.join(_eic_meter_sql(item) for item in candidates) + ')'
    )
    if meter_column in available:
        original = f'CAST(s.{_identifier(meter_column)} AS VARCHAR)'
        existing = f'TRIM({original})'
        projected = (
            f"CASE WHEN {existing} IS NULL OR {existing} = '' "
            f"OR LOWER({existing}) IN ('none', 'nan', 'null', '<na>') "
            f'THEN {derived} ELSE {original} END'
        )
    else:
        projected = derived
    names = list(original_names)
    if meter_column not in available:
        names.append(meter_column)
    projection = ', '.join(
        f'{projected} AS {_identifier(name)}' if name == meter_column
        else f's.{_identifier(name)}'
        for name in names
    )
    return f'SELECT {projection} FROM ({source_sql}) AS s'
