"""Table display formatting is independent of sort/filter raw value and metadata."""
from datetime import date, datetime, timezone

import pytest

pytest.importorskip('PySide6')
pytest.importorskip('duckdb')
from PySide6.QtCore import Qt

from lum_app.desktop.table_model import PageTableModel, display_value
from lum_app.storage.query import ColumnInfo, PageResult


def test_display_role_localizes_only_known_temporal_columns():
    columns = (
        ColumnInfo('effectiveDate', 'DATE'),
        ColumnInfo('meter__effectiveDateStart', 'VARCHAR'),
        ColumnInfo('_lum_extracted_at', 'VARCHAR'),
        ColumnInfo('summary__version', 'TIMESTAMP WITH TIME ZONE'),
        ColumnInfo('meterId', 'VARCHAR'),
        ColumnInfo('_lum_period', 'VARCHAR'),
        ColumnInfo('consumption', 'DOUBLE'),
        ColumnInfo('customText', 'VARCHAR'),
    )
    raw_timestamp = datetime(2026, 9, 1, 10, 2, tzinfo=timezone.utc)
    raw_row = (
        date(2026, 9, 1), '2026-09-01T11:05:00Z', '2026-09-01T10:02:00+00:00',
        raw_timestamp, '2026-09-01', '2026-09', 123.25, 'not-a-date',
    )
    model = PageTableModel()
    model.set_result(PageResult(columns, (raw_row,), 1, 100, 0, False))
    want = (
        '01.09.2026', '01.09.2026 - 14.05', '01.09.2026 - 13.02',
        '01.09.2026 - 13.02', '2026-09-01', 'Eylül 2026', '123.25', 'not-a-date',
    )
    for col, expected in enumerate(want):
        ix = model.index(0, col)
        assert model.data(ix, Qt.DisplayRole) == expected
        assert model.data(ix, Qt.UserRole) == raw_row[col]
        assert model.data(ix, Qt.ToolTipRole) == display_value(raw_row[col])
        assert model.headerData(col, Qt.Horizontal, Qt.DisplayRole) == columns[col].name
    assert model.data(model.index(0, 6), Qt.TextAlignmentRole) == int(
        Qt.AlignRight | Qt.AlignVCenter
    )


def test_bad_iso_value_remains_visible_without_crash():
    model = PageTableModel()
    model.set_result(PageResult((ColumnInfo('effectiveDate', 'VARCHAR'),),
                                (('wrong-date',),), 1, 100, 0, False))
    assert model.data(model.index(0, 0), Qt.DisplayRole) == 'wrong-date'
    assert model.data(model.index(0, 0), Qt.UserRole) == 'wrong-date'
