from datetime import date, datetime, timezone
from types import SimpleNamespace

from lum_app.storage.column_presentation import column_headers, normalize_canonical_value


def snap(entries):
    return {'schema_version': 1, 'revision': 1, 'entries': entries, 'history': [{}]}


def cols(*names):
    return tuple(SimpleNamespace(name=n, data_type='VARCHAR') for n in names)


def test_raw_column_identity_is_unchanged_by_friendly_headings():
    dic = snap({'monthly_summary': {'production': {
        'effectiveDate': {'display_name': 'Donem'},
        'meterId': {'display_name': 'Sayac Numarasi'},
    }}})
    values = column_headers(cols('effectiveDate', 'meterId', '_lum_period'),
                            dic, (('', 'monthly_summary', 'production'),))
    assert values == {'effectiveDate': 'Donem', 'meterId': 'Sayac Numarasi', '_lum_period': '_lum_period'}


def test_merged_prefix_resolves_two_datasets_without_automatic_join():
    dic = snap({
        'monthly_summary': {'production': {'effectiveDate': {'display_name': 'Donem'}}},
        'approved_meter': {'approved_meter_normalized': {'period': {'display_name': 'Donem'}}},
    })
    fields = ('summary__effectiveDate', 'meter__period', 'summary__meterId')
    labels = column_headers(cols(*fields), dic, (
        ('summary__', 'monthly_summary', 'production'),
        ('meter__', 'approved_meter', 'approved_meter_normalized'),
    ))
    assert labels['summary__effectiveDate'] == 'Donem [summary__effectiveDate]'
    assert labels['meter__period'] == 'Donem [meter__period]'
    assert labels['summary__meterId'] == 'summary__meterId'
    assert set(labels) == set(fields)


def test_same_display_name_from_same_dataset_disambiguated():
    dic = snap({'monthly_summary': {'consumption': {
        'period': {'display_name': 'Donem'}, 'effectiveDate': {'display_name': 'Donem'}
    }}})
    labels = column_headers(cols('period', 'effectiveDate'), dic,
                            (('', 'monthly_summary', 'consumption'),))
    assert labels == {'period': 'Donem [period]', 'effectiveDate': 'Donem [effectiveDate]'}


def test_month_conversion_is_explicit_and_rejects_malformed_dates():
    cases = (
        ('2026-10', ('2026-10', 'ok')),
        ('2026-10-01T00:00:00+03:00', ('2026-10', 'ok')),
        (date(2026, 11, 30), ('2026-11', 'ok')),
        (datetime(2026, 12, 1, 4, 3, tzinfo=timezone.utc), ('2026-12', 'ok')),
        ('2026-13', (None, 'invalid')),
        ('not a date', (None, 'invalid')),
        (None, (None, 'null')),
    )
    for value, want in cases:
        assert normalize_canonical_value(value, 'period_month') == want


def test_meter_id_preserves_leading_zeroes():
    assert normalize_canonical_value('000125', 'meter_id') == ('000125', 'ok')
    assert normalize_canonical_value(' 000125 ', 'meter_id') == ('000125', 'ok')
    assert normalize_canonical_value(None, 'meter_id') == (None, 'null')
    assert normalize_canonical_value('00125', 'unapproved_field') == (None, 'requires_approval')


def test_aware_timestamp_month_is_istanbul_calendar_month():
    assert normalize_canonical_value('2026-10-31T22:00:00+00:00', 'period_month') == ('2026-11', 'ok')
