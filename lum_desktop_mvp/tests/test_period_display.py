from lum_app.temporal import format_period_label


def test_period_labels_are_turkish_but_month_key_is_unchanged():
    assert format_period_label('2026-09') == 'Eylül 2026'
    assert format_period_label('2026-10') == 'Ekim 2026'
    assert format_period_label('2026-01') == 'Ocak 2026'
    assert format_period_label('2026-12') == 'Aralık 2026'


def test_invalid_and_empty_months_are_not_faked():
    assert format_period_label('2026-13') == '2026-13'
    assert format_period_label('') == ''
    assert format_period_label('2026-09-01') == '2026-09-01'


def test_month_only_technical_column_can_be_displayed_in_turkish():
    from lum_app.temporal import format_period_cell
    assert format_period_cell('2026-10', '_lum_period') == 'Ekim 2026'
    assert format_period_cell('2026-09', 'summary___lum_period') == 'Eylül 2026'
    assert format_period_cell('2026-10', 'meterId') is None
    assert format_period_cell('2026-10-01', '_lum_period') is None
