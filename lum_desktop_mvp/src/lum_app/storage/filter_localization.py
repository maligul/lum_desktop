"""Query-only presentation of temporal filters; never change source values.

All caller supplied text is passed as a SQL parameter.  SQL expressions are
formed solely from names already validated and quoted by QueryEngine.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from lum_app.temporal import _TURKISH_MONTHS, _is_temporal_column, format_period_label, format_temporal


def parse_display_temporal(text: object) -> date | datetime | None:
    """Parse only unambiguous Turkish display dates, not raw ISO or IDs."""
    if not isinstance(text, str):
        return None
    cleaned = text.strip()
    for mask, length in (('%d.%m.%Y - %H.%M', 18), ('%d.%m.%Y', 10)):
        if len(cleaned) != length:
            continue
        try:
            parsed = datetime.strptime(cleaned, mask)
            if parsed.strftime(mask) != cleaned:
                continue
            return parsed if length == 18 else parsed.date()
        except ValueError:
            continue
    return None


def _name(identifier: str) -> str:
    return identifier.removeprefix('"').removesuffix('"').replace('""', '"')


def _kind(data_type: str) -> str:
    return str(data_type).upper().strip()


def _raw_text(identifier: str) -> str:
    return f'CAST({identifier} AS VARCHAR)'


def local_temporal_expression(identifier: str, data_type: str) -> str:
    """Return comparable local TIMESTAMP for dates, ISO VARCHAR and timestamp types.

    ISO text containing an explicit UTC offset is converted to Istanbul;
    naive local date/times are *not* shifted.  Invalid strings become NULL.
    """
    dtype = _kind(data_type)
    if 'WITH TIME ZONE' in dtype or dtype == 'TIMESTAMPTZ':
        return f'(CAST({identifier} AS TIMESTAMPTZ) AT TIME ZONE \'Europe/Istanbul\')'
    if dtype == 'DATE' or dtype.startswith('TIMESTAMP') or dtype.startswith('DATETIME'):
        return f'CAST({identifier} AS TIMESTAMP)'
    raw = _raw_text(identifier)
    explicit_zone = (
        f"regexp_matches({raw}, '([Zz]|[+-][0-9]{{2}}:[0-9]{{2}})$')"
    )
    return (
        f'(CASE WHEN {explicit_zone} '
        f'THEN TRY_CAST({raw} AS TIMESTAMPTZ) AT TIME ZONE \'Europe/Istanbul\' '
        f'ELSE TRY_CAST({raw} AS TIMESTAMP) END)'
    )


def display_temporal_expression(identifier: str, data_type: str) -> str:
    """Match PageTableModel's date-only vs datetime display, in Istanbul time."""
    dtype = _kind(data_type)
    local = local_temporal_expression(identifier, dtype)
    if dtype == 'DATE':
        return f"strftime({local}, '%d.%m.%Y')"
    if dtype.startswith('TIMESTAMP') or dtype.startswith('DATETIME'):
        return f"strftime({local}, '%d.%m.%Y - %H.%M')"
    raw = _raw_text(identifier)
    return (
        '(CASE '
        f"WHEN regexp_full_match({raw}, '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}') "
        f"THEN strftime(TRY_CAST({raw} AS DATE), '%d.%m.%Y') "
        f"WHEN {local} IS NOT NULL THEN strftime({local}, '%d.%m.%Y - %H.%M') "
        f'ELSE {raw} END)'
    )



def _parse_period_label(text: object) -> str | None:
    if not isinstance(text, str):
        return None
    words = text.strip().split()
    if len(words) != 2 or len(words[1]) != 4 or not words[1].isdigit():
        return None
    for month, label in enumerate(_TURKISH_MONTHS, 1):
        if words[0].casefold() == label.casefold():
            return f'{words[1]}-{month:02d}'
    return None


def _period_display_expression(identifier: str) -> str:
    raw = _raw_text(identifier)
    cases = ' '.join(
        f"WHEN '{month:02d}' THEN '{label}'"
        for month, label in enumerate(_TURKISH_MONTHS, 1)
    )
    return (
        f"(CASE WHEN regexp_full_match({raw}, '[0-9]{{4}}-(0[1-9]|1[0-2])') "
        f"THEN ((CASE SUBSTRING({raw}, 6, 2) {cases} END) || ' ' || SUBSTRING({raw}, 1, 4)) "
        f'ELSE {raw} END)'
    )

def localized_filter_sql(
    identifier: str,
    data_type: str,
    operator: str,
    value: object,
    second_value: object = None,
) -> tuple[str, list[object]] | None:
    """Return SQL+bound parameters for localized temporal input, or None.

    Raw ISO input returns None so the existing QueryEngine filter behavior stays
    available.  Partial 'contains' input searches formatted AND raw text.
    """
    column_name = _name(identifier)
    semantic_name = column_name.lower().removeprefix('summary__').removeprefix('meter__')
    if semantic_name == '_lum_period':
        raw = _raw_text(identifier)
        period = _parse_period_label(value)
        if operator == 'contains':
            term = f'%{value}%'
            return f'({_period_display_expression(identifier)} ILIKE ? OR {raw} ILIKE ?)', [term, term]
        if period is not None and operator in {'equals', 'not_equals'}:
            op = '=' if operator == 'equals' else '<>'
            return f'({raw} {op} ?)', [period]
        if period is not None and operator in {'greater', 'greater_equal', 'less', 'less_equal'}:
            op = {'greater': '>', 'greater_equal': '>=', 'less': '<', 'less_equal': '<='}[operator]
            return f'({raw} {op} ?)', [period]
        if operator == 'between' and period is not None:
            second_period = _parse_period_label(second_value)
            if second_period is not None:
                return f'({raw} BETWEEN ? AND ?)', [period, second_period]
        return None
    if not _is_temporal_column(column_name, data_type):
        return None
    if operator in {'is_null', 'not_null', 'in'}:
        return None
    parsed = parse_display_temporal(value)
    second = parse_display_temporal(second_value)
    if operator == 'contains':
        shown = display_temporal_expression(identifier, data_type)
        raw = _raw_text(identifier)
        term = f'%{value}%'
        return f'({shown} ILIKE ? OR {raw} ILIKE ?)', [term, term]
    if parsed is None:
        return None
    display = display_temporal_expression(identifier, data_type)
    is_day = isinstance(parsed, date) and not isinstance(parsed, datetime)
    if operator in {'equals', 'not_equals'}:
        if is_day:
            clause = f'({display} LIKE ? OR {display} LIKE ?)'
            args: list[object] = [parsed.strftime('%d.%m.%Y'), parsed.strftime('%d.%m.%Y') + ' - %']
        else:
            clause = f'({display} = ?)'
            args = [parsed.strftime('%d.%m.%Y - %H.%M')]
        if operator == 'not_equals':
            clause = f'(NOT {clause})'
        return clause, args

    local = local_temporal_expression(identifier, data_type)
    if operator == 'between':
        if second is None:
            return None
        start = datetime.combine(parsed, datetime.min.time()) if is_day else parsed
        end_is_day = isinstance(second, date) and not isinstance(second, datetime)
        end = datetime.combine(second, datetime.min.time()) if end_is_day else second
        # Half-open range includes the last requested day/minute.
        end += timedelta(days=1) if end_is_day else timedelta(minutes=1)
        return (
            f'({local} >= TRY_CAST(? AS TIMESTAMP) AND {local} < TRY_CAST(? AS TIMESTAMP))',
            [start.isoformat(' '), end.isoformat(' ')],
        )
    if operator in {'greater', 'greater_equal', 'less', 'less_equal'}:
        boundary = datetime.combine(parsed, datetime.min.time()) if is_day else parsed
        if operator in {'greater', 'less_equal'}:
            boundary += timedelta(days=1) if is_day else timedelta(minutes=1)
        symbol = {'greater': '>=', 'greater_equal': '>=', 'less': '<', 'less_equal': '<'}[operator]
        return f'({local} {symbol} TRY_CAST(? AS TIMESTAMP))', [boundary.isoformat(' ')]
    return None


def display_filter_value(value: object, column_name: str, data_type: str) -> str:
    """A human label for a distinct raw value, without changing its identity."""
    if value is None:
        return '(Boş)'
    name = column_name.lower().removeprefix('summary__').removeprefix('meter__')
    if name in {'period', '_lum_period'} and isinstance(value, str):
        label = format_period_label(value)
        if label != value:
            return label
    return format_temporal(value, column_name=column_name, data_type=data_type) or str(value)
