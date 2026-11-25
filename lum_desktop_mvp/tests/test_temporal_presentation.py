"""Localized display must not rewrite source timestamps, periods, or meter identifiers."""
from datetime import date, datetime, timezone

import pytest

from lum_app.errors import ConfigurationError

from lum_app.temporal import (
    format_run_time, format_temporal, parse_temporal, period_from_calendar, run_minute_key,
)


@pytest.mark.parametrize(('raw', 'column', 'dtype', 'expected'), [
    ('2026-09-24T11:09:00Z', '_lum_extracted_at', 'VARCHAR', '24.09.2026 - 14.09'),
    ('2026-09-24T14:09:00+03:00', '_lum_extracted_at', 'VARCHAR', '24.09.2026 - 14.09'),
    (datetime(2026, 9, 24, 14, 9), 'version', 'TIMESTAMP', '24.09.2026 - 14.09'),
    (date(2026, 9, 1), 'effectiveDate', 'DATE', '01.09.2026'),
    ('2026-09-01', 'effectiveDate', 'VARCHAR', '01.09.2026'),
    ('2026-09-01T10:02:00Z', 'random', 'TIMESTAMPTZ', '01.09.2026 - 13.02'),
    ('2026-09-01T00:00:00+03:00', 'meter__effectiveDateStart', 'VARCHAR',
     '01.09.2026 - 00.00'),
    ('2026-09-24T11:09:00Z', 'summary__version', 'VARCHAR', '24.09.2026 - 14.09'),
    ('2026-09', '_lum_period', 'VARCHAR', None),
    ('2026-09-01', 'meterId', 'VARCHAR', None),
    ('2026-09-01', 'companyName', 'VARCHAR', None),
    ('garbled', 'effectiveDate', 'VARCHAR', None),
    (None, 'effectiveDate', 'TIMESTAMP', None),
    ('2026-09-24T11:09:00Z', 'companyName', 'VARCHAR', None),
    ('2026-09-24T11:09:00Z', '', 'VARCHAR', None),
])
def test_turkish_temporal_format_is_metadata_driven(raw, column, dtype, expected):
    assert format_temporal(raw, column_name=column, data_type=dtype) == expected


def test_timezone_aware_uses_istanbul_and_original_is_untouched():
    original = datetime(2026, 9, 24, 11, 9, tzinfo=timezone.utc)
    projected = parse_temporal(original, column_name='_lum_extracted_at')
    assert projected.hour == 14
    assert projected.utcoffset().total_seconds() == 10800
    assert original.hour == 11
    assert original.utcoffset().total_seconds() == 0


def test_naive_datetime_remains_naive_and_hour_is_unchanged():
    original = datetime(2026, 9, 24, 14, 9)
    projected = parse_temporal(original, column_name='version')
    assert projected == original
    assert projected.tzinfo is None


def test_period_from_calendar_validates_range_via_original_contract():
    assert period_from_calendar(2026, 9) == '2026-09'
    with pytest.raises(ConfigurationError):
        period_from_calendar(2026, 13)
    with pytest.raises(ConfigurationError):
        period_from_calendar(1999, 1)


def test_run_time_prefers_manifest_instant_and_can_fallback_to_id():
    run_id = 'r-20260924T140930-e2d4128c'
    assert format_run_time('2026-09-24T11:09:00Z', run_id) == '24.09.2026 - 14.09'
    assert format_run_time('', run_id) == '24.09.2026 - 14.09'
    assert run_minute_key('', run_id) == '2026-09-24 14:09'
    assert run_minute_key('2026-09-24T11:09:00Z', run_id) == '2026-09-24 14:09'


def test_run_time_bad_legacy_value_is_not_crash_or_fake_date():
    assert format_run_time('invalid', 'not-a-run-id') == 'invalid'
    assert run_minute_key('invalid', 'not-a-run-id').startswith('unknown:')
