from datetime import date, datetime
from lum_app.storage.filter_localization import (
    parse_display_temporal,
    display_temporal_expression,
    local_temporal_expression,
    localized_filter_sql,
    display_filter_value,
)


def test_user_date_parse_only_localized_date_not_identifiers():
    assert parse_display_temporal('01.10.2026') == date(2026, 10, 1)
    assert parse_display_temporal('01.10.2026 - 13.20') == datetime(2026, 10, 1, 13, 20)
    for text in ('2026-10', '2026-10-01', '01.13.2026', '200188710', '01.10.2026 - 25.00'):
        assert parse_display_temporal(text) is None


def test_sql_projection_preserves_date_only_for_varchar_and_adjusts_timezones():
    raw = display_temporal_expression('"effectiveDate"', 'VARCHAR')
    assert 'TIMESTAMPTZ' in raw
    assert 'Europe/Istanbul' in raw
    assert '%d.%m.%Y' in raw
    assert 'CASE WHEN' in raw
    assert 'AT TIME ZONE' in local_temporal_expression('"version"', 'TIMESTAMPTZ')
    assert 'AT TIME ZONE' not in local_temporal_expression('"version"', 'TIMESTAMP')


def test_friendly_equals_date_matches_entire_day_even_when_timestamps_have_hours():
    sql, params = localized_filter_sql('"effectiveDate"', 'VARCHAR', 'equals', '01.10.2026')
    assert 'LIKE ?' in sql
    assert params == ['01.10.2026', '01.10.2026 - %']


def test_friendly_minute_equals_matches_the_visible_minute():
    sql, params = localized_filter_sql('"version"', 'TIMESTAMP', 'equals', '01.10.2026 - 13.20')
    assert ' = ?' in sql
    assert params == ['01.10.2026 - 13.20']


def test_contains_accepts_displayed_date_and_retains_raw_iso_search():
    sql, params = localized_filter_sql('"version"', 'VARCHAR', 'contains', '10.2026')
    assert sql.count('ILIKE ?') == 2
    assert params == ['%10.2026%', '%10.2026%']
    _, old_params = localized_filter_sql('"version"', 'VARCHAR', 'contains', '2026-10')
    assert old_params == ['%2026-10%', '%2026-10%']


def test_between_friendly_dates_includes_last_day_and_respects_order():
    sql, params = localized_filter_sql('"effectiveDate"', 'VARCHAR', 'between', '01.10.2026', '31.10.2026')
    assert ' >= ' in sql and ' < ' in sql
    assert params == ['2026-10-01 00:00:00', '2026-11-01 00:00:00']


def test_raw_values_and_non_temporal_columns_do_not_change():
    assert localized_filter_sql('"version"', 'VARCHAR', 'equals', '2026-10-01T00:00:00+03:00') is None
    assert localized_filter_sql('"meterId"', 'VARCHAR', 'contains', '01.10.2026') is None
    assert localized_filter_sql('"version"', 'VARCHAR', 'is_null', None) is None


def test_suggestions_format_turkish_but_keep_raw_source_available():
    assert display_filter_value('2026-10-01T00:00:00+03:00', 'effectiveDate', 'VARCHAR') == '01.10.2026 - 00.00'
    assert display_filter_value('2026-10', '_lum_period', 'VARCHAR') == 'Ekim 2026'
    assert display_filter_value('200188710', 'meterId', 'VARCHAR') == '200188710'


def test_month_filter_uses_display_month_without_changing_raw_value():
    sql, params = localized_filter_sql('"_lum_period"', 'VARCHAR', 'equals', 'Ekim 2026')
    assert ' = ?' in sql
    assert params == ['2026-10']
    query, search_params = localized_filter_sql('"_lum_period"', 'VARCHAR', 'contains', 'Ekim')
    assert 'ILIKE ?' in query
    assert search_params == ['%Ekim%', '%Ekim%']
