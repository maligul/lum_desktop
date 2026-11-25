"""Real XlsxWriter output: native Excel dates with source IDs/numbers untouched.

The query engine is replaced only at its external DuckDB boundary so this
suite can run offline without DuckDB; ExcelExporter itself is unmodified.
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

openpyxl = pytest.importorskip("openpyxl")


class _Cursor:
    def __init__(self, values, *, fail=False):
        self.values = list(values)
        self.position = 0
        self.fail = fail

    def fetchone(self):
        return self.values[0]

    def fetchmany(self, size):
        if self.fail:
            raise OSError('synthetic export failure')
        data = self.values[self.position:self.position + size]
        self.position += len(data)
        return data


class _Connection:
    def __init__(self, rows, *, fail=False):
        self.rows = rows
        self.fail = fail

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, sql, parameters):
        if 'COUNT(*)' in sql:
            return _Cursor([(len(self.rows),)])
        return _Cursor(self.rows, fail=self.fail)


class _Engine:
    def __init__(self, columns, rows, *, fail=False):
        self.columns = columns
        self.rows = rows
        self.fail = fail

    def select_sql(self, source_sql, filters):
        return 'SELECT * FROM fake_rows', [], self.columns

    def connect(self):
        return _Connection(self.rows, fail=self.fail)


def _load_exporter(monkeypatch):
    """Load the real exporter with a stub only for query class annotations."""
    import lum_app.storage
    stub = ModuleType('lum_app.storage.query')
    stub.FilterSpec = type('FilterSpec', (), {})
    stub.QueryEngine = type('QueryEngine', (), {})
    path = Path(__file__).resolve().parents[1] / 'src/lum_app/storage/export.py'
    spec = importlib.util.spec_from_file_location('lum_app.storage._xlsx_contract', path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as ctx:
        ctx.setitem(sys.modules, 'lum_app.storage.query', stub)
        spec.loader.exec_module(module)
    return module


def test_temporal_excel_cells_are_native_dates_and_numbers_unchanged(tmp_path, monkeypatch):
    module = _load_exporter(monkeypatch)
    columns = tuple(SimpleNamespace(name=name, data_type=dtype) for name, dtype in (
        ('effectiveDate', 'DATE'), ('approvedAt', 'TIMESTAMP'),
        ('_lum_extracted_at', 'VARCHAR'), ('meter__effectiveDateStart', 'VARCHAR'),
        ('_lum_period', 'VARCHAR'), ('meterId', 'VARCHAR'),
        ('withdrawal', 'DOUBLE'), ('effectiveDateEnd', 'VARCHAR'),
    ))
    rows = ((
        date(2026, 9, 1), datetime(2026, 9, 1, 13, 2),
        '2026-09-01T10:02:00Z', '2026-09-01T13:02:00+03:00',
        '2026-09', '2026-09-01', 14.45566, 'not-an-iso-date',
    ),)
    path = tmp_path / 'report.xlsx'
    assert module.ExcelExporter(_Engine(columns, rows)).export(
        'any', (), path, max_rows=10
    ) == 1
    wb = openpyxl.load_workbook(path, data_only=True)
    sheet = wb.active
    assert sheet['A2'].value.date() == date(2026, 9, 1)
    assert sheet['A2'].number_format.lower() == 'dd.mm.yyyy'
    for col in 'BCD':
        assert sheet[f'{col}2'].value == datetime(2026, 9, 1, 13, 2)
        assert sheet[f'{col}2'].number_format.lower() == 'dd.mm.yyyy" - "hh.mm'
    assert sheet['E2'].value == '2026-09'
    assert sheet['F2'].value == '2026-09-01'
    assert sheet['G2'].value == pytest.approx(14.45566)
    assert sheet['H2'].value == 'not-an-iso-date'
    assert sheet['A1'].value == 'effectiveDate'
    assert any(
        dim.min <= 3 <= dim.max and dim.width >= 20
        for dim in sheet.column_dimensions.values()
    )  # a grouped column range includes the timestamp field
    assert sheet.freeze_panes == 'A2'
    wb.close()


def test_streaming_sheet_rollover_keeps_date_formats(tmp_path, monkeypatch):
    module = _load_exporter(monkeypatch)
    monkeypatch.setattr(module, 'EXCEL_DATA_ROWS_PER_SHEET', 2)
    col = SimpleNamespace(name='effectiveDate', data_type='DATE')
    rows = ((date(2026, 9, 1),), (date(2026, 9, 2),), (date(2026, 9, 3),))
    path = tmp_path / 'two_sheets.xlsx'
    assert module.ExcelExporter(_Engine((col,), rows)).export(
        'any', (), path, max_rows=None
    ) == 3
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ['Veri_1', 'Veri_2']
    assert wb['Veri_1']['A3'].value.date() == date(2026, 9, 2)
    assert wb['Veri_2']['A2'].value.date() == date(2026, 9, 3)
    wb.close()


def test_export_failure_keeps_original_and_removes_temporary_file(tmp_path, monkeypatch):
    module = _load_exporter(monkeypatch)
    col = SimpleNamespace(name='effectiveDate', data_type='DATE')
    target = tmp_path / 'existing.xlsx'
    target.write_bytes(b'original')
    with pytest.raises(OSError, match='synthetic export failure'):
        module.ExcelExporter(_Engine((col,), ((date(2026, 9, 1),),), fail=True)).export(
            'any', (), target, max_rows=10
        )
    assert target.read_bytes() == b'original'
    assert list(tmp_path.glob('.xl-*')) == []
