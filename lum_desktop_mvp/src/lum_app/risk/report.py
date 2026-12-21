"""Excel output of a risk run (v0.1.49: sheets 1–4 + company findings)."""
from __future__ import annotations

import os
from pathlib import Path

import pyarrow as pa

from lum_app.atomic import create_sibling_temp

HOURLY_LIMIT = 100_000
KIND_LABELS = {'production': 'Üretim', 'consumption': 'Tüketim'}
HEADERS = {
    'kind': 'Tür', 'meter': 'Tesis', 'meter_key': 'Anahtar', 'facility_class': 'Tesis Sınıfı', 'vkn': 'VKN', 'group_no': 'Grup No',
    'reading_company': 'Okuyan Kurum ID', 'reading_company_name': 'Okuyan Kurum',
    'source_type': 'Kaynak Türü', 'region': 'Bölge', 'city': 'Şehir', 'power_kw': 'Güç (kW)',
    'risk': 'Risk Skoru', 'level': 'Risk Seviyesi', 'triggered_checks': 'Tetiklenen Kontroller',
    'anomaly_months': 'Anomalili Ay', 'months': 'Ay', 'anomaly_ratio': 'Anomali Oranı',
    'reasons': 'Nedenler', 's_K1': 'K1 Gece güneş', 's_K2': 'K2 Akran', 's_K3': 'K3 Sıçrama',
    's_K4': 'K4 Grup içi', 's_K8': 'K8 Sıfır saat', 'facilities': 'Tesis Sayısı',
    'avg_risk': 'Ortalama Risk', 'max_risk': 'En Yüksek Risk', 'high_risk': 'Yüksek Riskli Tesis',
    'flagged': 'Bulgulu Tesis', 'company': 'Okuyan Kurum ID', 'period': 'Dönem', 'score': 'Skor',
    'reason': 'Neden', 'time': 'Zaman', 'kwh': 'kWh',
}


def _cell(column: str, value):
    if column == 'kind':
        return KIND_LABELS.get(value, value)
    return value


def _sheet(book, title: str, table: pa.Table, *, limit: int | None = None, note_total: bool = False):
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    sheet = book.create_sheet(title)
    sheet.freeze_panes = 'A2'
    columns = table.column_names
    for index, column in enumerate(columns, 1):
        letter = sheet.column_dimensions[_letter(index)]
        letter.width = 48 if column in ('reasons', 'reason') else 16
    header = []
    for column in columns:
        cell = WriteOnlyCell(sheet, value=HEADERS.get(column, column))
        cell.font = Font(bold=True)
        header.append(cell)
    sheet.append(header)
    written = 0
    for batch in table.to_batches(5000):
        for row in batch.to_pylist():
            if limit is not None and written >= limit:
                break
            sheet.append([_cell(c, row[c]) for c in columns])
            written += 1
    if limit is not None and table.num_rows > limit and note_total:
        sheet.append([f'İlk {limit:,} satır yazıldı (toplam {table.num_rows:,}).'.replace(',', '.')])
    return sheet


def _letter(index: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(index)


def write_excel(path: Path, *, summary: dict, risk: pa.Table, hourly_points: pa.Table,
                groups: pa.Table, companies: pa.Table) -> None:
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    path = Path(path)
    descriptor, temporary = create_sibling_temp(path, prefix='.risk-')
    os.close(descriptor)
    try:
        book = openpyxl.Workbook(write_only=True)
        sheet = book.create_sheet('Genel Özet')
        sheet.column_dimensions['A'].width = 34
        sheet.column_dimensions['B'].width = 60
        title = WriteOnlyCell(sheet, value='LÜM Risk Analizi — Genel Özet')
        title.font = Font(bold=True)
        sheet.append([title])
        for key, value in summary.items():
            sheet.append([key, value])
        if hourly_points.num_rows > HOURLY_LIMIT:
            sheet.append(['Saatlik Anomaliler', f'İlk {HOURLY_LIMIT} satır yazıldı '
                                                f'(toplam {hourly_points.num_rows}).'])
        _sheet(book, 'Tesis Risk Listesi', risk)
        _sheet(book, 'Saatlik Anomaliler', hourly_points, limit=HOURLY_LIMIT, note_total=True)
        _sheet(book, 'VKN-Grup Analizi', groups)
        _sheet(book, 'Kurum Bulguları', companies)
        book.save(temporary)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
