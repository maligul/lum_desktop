"""Excel headings use dictionary labels, cells and physical fields remain intact."""
from types import SimpleNamespace

import pytest

openpyxl = pytest.importorskip('openpyxl')
from test_export_temporal import _load_exporter, _Engine


def test_custom_heading_does_not_modify_values_or_original_column(tmp_path, monkeypatch):
    module = _load_exporter(monkeypatch)
    fields = (
        SimpleNamespace(name='meterId', data_type='VARCHAR'),
        SimpleNamespace(name='withdrawal', data_type='DOUBLE'),
    )
    output = tmp_path / 'friendly.xlsx'
    module.ExcelExporter(_Engine(fields, [('00012', 1.2345)])).export(
        'SELECT *', (), output, max_rows=10,
        header_labels={'meterId': 'Sayac Kimligi', 'withdrawal': 'Tuketim (kWh)'},
    )
    wb = openpyxl.load_workbook(output)
    assert wb.active['A1'].value == 'Sayac Kimligi'
    assert wb.active['B1'].value == 'Tuketim (kWh)'
    assert wb.active['A2'].value == '00012'
    assert wb.active['B2'].value == pytest.approx(1.2345)
    assert fields[0].name == 'meterId'
    wb.close()


def test_without_dictionary_existing_export_heading_is_unchanged(tmp_path, monkeypatch):
    module = _load_exporter(monkeypatch)
    fields = (SimpleNamespace(name='_lum_period', data_type='VARCHAR'),)
    output = tmp_path / 'raw.xlsx'
    module.ExcelExporter(_Engine(fields, [('2026-09',)])).export(
        'SELECT *', (), output, max_rows=10,
    )
    wb = openpyxl.load_workbook(output)
    assert wb.active['A1'].value == '_lum_period'
    assert wb.active['A2'].value == '2026-09'
    wb.close()


def test_shared_caption_that_looks_like_formula_is_plain_excel_text(tmp_path, monkeypatch):
    module = _load_exporter(monkeypatch)
    fields = (SimpleNamespace(name='meterId', data_type='VARCHAR'),)
    path = tmp_path / 'safe_heading.xlsx'
    module.ExcelExporter(_Engine(fields, [('0001',)])).export(
        'SELECT *', (), path, max_rows=10, header_labels={'meterId': '=1+1'},
    )
    wb = openpyxl.load_workbook(path, data_only=False)
    assert wb.active['A1'].value == '=1+1'
    assert wb.active['A1'].data_type == 's'  # not an executable formula
    wb.close()
