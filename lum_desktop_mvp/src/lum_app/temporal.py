"""Presentation-only Turkish datetime rules shared by Qt and Excel exports.

No source field, manifest, query parameter or incoming API payload is rewritten.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from lum_app.paths import normalize_period

_ISTANBUL = ZoneInfo('Europe/Istanbul')
_DATE_ONLY = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_DATETIME_PREFIX = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?$', re.I)
_RUN_ID = re.compile(r'^r-(\d{8})T(\d{6})-[a-zA-Z0-9_-]+$')
_IDENTIFIERS = {'meterid', 'uniqueid', 'etso', 'etsocode', 'eic', 'runid', 'sourceid'}
_TIME_NAMES = {
    'version', 'effectivedate', 'effectivedatestart', 'effectivedateend',
    'period', 'extractedat', 'startedat', 'finishedat', 'createdat', 'updatedat',
    'lastmodifiedat', 'lastupdatedat', 'readingdate', 'timestamp', 'date',
}


def _is_temporal_column(column_name: str, data_type: str) -> bool:
    name = str(column_name).strip()
    for prefix in ('summary__', 'meter__'):
        if name.lower().startswith(prefix):
            name = name[len(prefix):]
            break
    simplified = name.lower().replace('_', '').replace(' ', '')
    if simplified in _IDENTIFIERS or simplified.endswith(('meterid', 'sourceid', 'runid')):
        return False
    dtype = str(data_type).upper().strip()
    if dtype == 'DATE' or dtype.startswith('TIMESTAMP') or dtype.startswith('DATETIME'):
        return True
    return (
        simplified in _TIME_NAMES
        or simplified.endswith(('date', 'datetime', 'timestamp', 'time', 'extractedat', 'startedat', 'finishedat'))
        or simplified.startswith(('effectivedate',))
    )


def parse_temporal(
    value: object, *, column_name: str = '', data_type: str = ''
) -> date | datetime | None:
    """Recognize a date by value AND metadata; never coerce identifier text."""
    if value is None or not _is_temporal_column(column_name, data_type):
        return None
    result: date | datetime
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = value
    elif isinstance(value, str):
        cleaned = value.strip()
        try:
            if _DATE_ONLY.fullmatch(cleaned):
                result = date.fromisoformat(cleaned)
            elif _DATETIME_PREFIX.fullmatch(cleaned):
                result = datetime.fromisoformat(
                    cleaned[:-1] + '+00:00' if cleaned.endswith(('Z', 'z')) else cleaned
                )
            else:
                return None
        except (ValueError, OverflowError):
            return None
    else:
        return None
    if isinstance(result, datetime) and result.tzinfo is not None:
        return result.astimezone(_ISTANBUL)
    return result


def format_temporal(
    value: object, *, column_name: str = '', data_type: str = ''
) -> str | None:
    parsed = parse_temporal(value, column_name=column_name, data_type=data_type)
    if parsed is None:
        return None
    if isinstance(parsed, datetime):
        return parsed.strftime('%d.%m.%Y - %H.%M')
    return parsed.strftime('%d.%m.%Y')


def period_from_calendar(year: int, month: int) -> str:
    """Keep the EPYS/ETL contract: always send YYYY-MM, never a Qt date."""
    return normalize_period(f'{year:04d}-{month:02d}')


def _run_datetime(extracted_at: str, run_id: str) -> datetime | None:
    parsed = parse_temporal(extracted_at, column_name='_lum_extracted_at')
    if isinstance(parsed, datetime):
        return parsed
    match = _RUN_ID.fullmatch(str(run_id))
    if match:
        try:
            return datetime.strptime(''.join(match.groups()), '%Y%m%d%H%M%S')
        except ValueError:
            pass
    return None


def format_run_time(extracted_at: str, run_id: str) -> str:
    result = _run_datetime(extracted_at, run_id)
    if result is not None:
        return result.strftime('%d.%m.%Y - %H.%M')
    return str(extracted_at).strip() or str(run_id)


def run_minute_key(extracted_at: str, run_id: str) -> str:
    result = _run_datetime(extracted_at, run_id)
    if result is not None:
        return result.strftime('%Y-%m-%d %H:%M')
    return 'unknown:' + str(run_id)


_TURKISH_MONTHS = (
    'Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
    'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık',
)


def format_period_label(period: str) -> str:
    """Readable month label for selectors; retain `YYYY-MM` as combo item data."""
    raw = str(period)
    if re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', raw):
        return f'{_TURKISH_MONTHS[int(raw[-2:]) - 1]} {raw[:4]}'
    return raw


def format_period_cell(value: object, column_name: str) -> str | None:
    """Show month-only manifest partition fields as readable months, without rewriting."""
    if not isinstance(value, str):
        return None
    semantic = str(column_name).lower().removeprefix('summary__').removeprefix('meter__')
    if semantic != '_lum_period':
        return None
    label = format_period_label(value)
    return label if label != value else None
