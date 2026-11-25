"""Regressions for versioned approved-meter interval normalization."""

import pandas as pd
import pytest

from lum_app.etl.meter_normalize import normalize_approved_meter_frame


def row(meter, version, start, end, supply, *, period='2026-09-01T00:00:00+03:00'):
    return {
        'meterId': meter, 'version': version, 'effectiveDate': period,
        'effectiveDateStart': f'{start}T00:00:00+03:00',
        'effectiveDateEnd': f'{end}T23:59:59+03:00',
        'supply': supply, 'withdrawal': supply / 2,
        'lossesSupply': supply, 'lossesWithdrawal': supply / 2,
    }


def test_full_month_wins_over_versioned_partial_ranges():
    frame = pd.DataFrame([
        row('200363657', '2', '2026-09-01', '2026-09-08', 80),
        row('200363657', '3', '2026-09-09', '2026-09-30', 220),
        row('200363657', '4', '2026-09-01', '2026-09-30', 300),
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, 'supply'] == 300
    assert result.loc[0, 'withdrawal'] == 150
    assert result.loc[0, 'version'] == '4'
    assert result.loc[0, 'supply_partial_sum'] == 300
    assert result.loc[0, 'normalize_kaynak'] == 'full_range_row'


def test_months_are_not_merged_for_same_meter_version():
    frame = pd.DataFrame([
        row('123', '9', '2026-08-01', '2026-08-31', 80, period='2026-08-01T00:00:00+03:00'),
        row('123', '9', '2026-09-01', '2026-09-30', 90),
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 2
    assert sorted(result['supply'].tolist()) == [80, 90]


def test_different_versions_disjoint_intervals_are_summed_without_full():
    frame = pd.DataFrame([
        row('42', '2', '2026-09-01', '2026-09-08', 80),
        row('42', '3', '2026-09-09', '2026-09-30', 220),
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, 'supply'] == 300
    assert result.loc[0, 'kontrol_durumu'] == 'full_satır_yok_parçalar_toplandı'


def test_partial_overlap_is_flagged_not_doubled():
    frame = pd.DataFrame([
        row('77', '2', '2026-09-01', '2026-09-15', 150),
        row('77', '3', '2026-09-09', '2026-09-30', 220),
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, 'kontrol_durumu'] == 'cakisan_araliklar_toplanmadi'
    assert pd.isna(result.loc[0, 'supply'])
    assert pd.isna(result.loc[0, 'withdrawal'])


def test_most_recent_full_version_wins_and_conflict_is_reported():
    frame = pd.DataFrame([
        row('333', '10', '2026-09-01', '2026-09-30', 310),
        row('333', '9', '2026-09-01', '2026-09-30', 300),
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, 'version'] == '10'
    assert result.loc[0, 'supply'] == 310
    assert result.loc[0, 'kontrol_durumu'] == 'birden_fazla_full_satır_tutarsız'


def test_one_partial_interval_is_not_mislabeled_a_full_month():
    frame = pd.DataFrame([row('555', '2', '2026-09-01', '2026-09-08', 80)])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, 'supply'] == 80
    assert result.loc[0, 'kontrol_durumu'] == 'full_satır_yok_parçalar_toplandı'


def test_partial_interval_containing_another_partial_is_not_full_month():
    frame = pd.DataFrame([
        row('555', '2', '2026-09-01', '2026-09-15', 150),
        row('555', '3', '2026-09-09', '2026-09-12', 40),
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, 'kontrol_durumu'] == 'cakisan_araliklar_toplanmadi'
    assert pd.isna(result.loc[0, 'supply'])


def test_exact_user_august_example_prefers_full_without_double_counting():
    """30-31 + 1-29 August plus whole August is one 1788.58071 withdrawal."""
    version = '2026-08-01T00:00:00+03:00'
    frame = pd.DataFrame([
        {
            'meterId': 'example-meter', 'version': version,
            'effectiveDate': version,
            'effectiveDateStart': f'{start}T00:00:00+03:00',
            'effectiveDateEnd': f'{end}T23:59:59+03:00',
            'supply': supply, 'withdrawal': withdrawal,
            'lossesSupply': supply, 'lossesWithdrawal': withdrawal,
        }
        for start, end, supply, withdrawal in [
            ('2026-08-30', '2026-08-31', 0, 155.05938),
            ('2026-08-01', '2026-08-29', 0.27846, 1633.52133),
            ('2026-08-01', '2026-08-31', 0.27846, 1788.58071),
        ]
    ])
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.iloc[0]['supply'] == pytest.approx(0.27846)
    assert result.iloc[0]['withdrawal'] == pytest.approx(1788.58071)
    assert result.iloc[0]['lossesWithdrawal'] == pytest.approx(1788.58071)
    assert result.iloc[0]['original_row_count'] == 3
    assert result.iloc[0]['normalize_kaynak'] == 'full_range_row'
