"""Excel output of a risk run (v0.1.49: sheets 1–4 + company findings)."""
from __future__ import annotations

import os
from pathlib import Path

import pyarrow as pa

from lum_app.atomic import create_sibling_temp

HOURLY_LIMIT = 100_000
KIND_LABELS = {'production': 'Üretim', 'consumption': 'Tüketim'}
# 22.12: Ekran 2 `region` is 'TR1' everywhere; kept in tables for compatibility, never shown.
HIDDEN_COLUMNS = frozenset({'region'})
HEADERS = {
    'kind': 'Tür', 'meter': 'Tesis', 'meter_key': 'Anahtar', 'facility_class': 'Tesis Sınıfı', 'vkn': 'VKN', 'group_no': 'Grup No',
    'reading_company': 'Okuyan Kurum ID', 'reading_company_name': 'Okuyan Kurum',
    'source_type': 'Kaynak Türü', 'region': 'Bölge', 'city': 'Şehir', 'power_kw': 'Güç (kW)',
    'risk': 'Risk Skoru', 'level': 'Risk Seviyesi', 'triggered_checks': 'Tetiklenen Kontroller',
    'anomaly_months': 'Anomalili Ay', 'anomaly_periods': 'Anomalili Dönemler', 'months': 'Ay', 'anomaly_ratio': 'Anomali Oranı',
    'reasons': 'Nedenler', 's_K1': 'K1 Gece güneş', 's_K2': 'K2 Akran', 's_K3': 'K3 Sıçrama',
    's_K4': 'K4 Grup içi', 's_K5': 'K5 Usulsüzlük benzerliği', 's_K6': 'K6 Isolation Forest',
    's_K8': 'K8 Sıfır saat', 's_K9': 'K9 Güç sınırı', 's_K10': 'K10 Güneş baz profili', 'deviation': 'Sapma (oran)',
    'baseline_level': 'Baz Seviye', 'baseline_corr': 'Biçim Benzerliği', 'reference': 'Referans', 'plants': 'Santral',
    'deviating': 'Sapan', 'deviating_share': 'Sapan Payı', 'below': 'Altında', 'above': 'Üstünde',
    'shape': 'Biçim Farklı', 'median_level': 'Ortanca Seviye', 'land_level': 'Araziye Göre Seviye',
    'distribution_region': 'Dağıtım Bölgesi (ED)', 'baseline_land_level': 'Araziye Göre Seviye', 'over_power_hours': 'Güç Üstü Saat',
    'over_power_kwh': 'Güç Üstü kWh', 'cap_hours': 'Tavan Saati', 'irregularity_type': 'Usulsüzlük Tipi', 'irregular_periods': 'Usulsüzlük Dönemleri',
    'rank': 'Risk Sırası', 'model': 'Model', 'rows': 'Satır (tesis-ay)', 'fallback_rows': 'Genel Modelle Skorlanan',
    'triggered': 'Bulgu', 'features': 'Değişkenler', 'facilities': 'Tesis Sayısı',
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
    columns = [c for c in table.column_names if c not in HIDDEN_COLUMNS]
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


COMPARISON_LABELS = (
    ('facilities', 'Tesis sayısı', None), ('irregular', 'Usulsüz tesis', None),
    ('irregular_flagged', 'Usulsüzlerden herhangi bir kontrolde bulgulu', None),
    ('irregular_flagged_k6', 'Usulsüzlerden K6 (model) bulgulu', None),
    ('avg_risk_irregular', 'Usulsüzlerin ortalama riski', 1), ('avg_risk_other', 'Diğerlerinin ortalama riski', 1),
    ('flagged_without_record', 'Bulgulu ama usulsüzlük kaydı olmayan tesis', None),
    ('high_facilities', 'Yüksek + Çok Yüksek seviyedeki tesis', None),
    ('high_irregular', '… bunlardan usulsüz', None),
    ('capture_top_1', 'İlk %1 içinde yakalama', 'pct'), ('capture_top_5', 'İlk %5 içinde yakalama', 'pct'),
    ('capture_top_10', 'İlk %10 içinde yakalama', 'pct'),
)
CHECK_TITLES = {'K1': 'Gece güneş üretimi', 'K2': 'Akran sapması', 'K3': 'Dönemsel sıçrama',
                'K4': 'Grup içi sapma', 'K5': 'Usulsüzlük benzerliği', 'K6': 'Isolation Forest',
                'K7': 'Kurum bazında sayı sıçraması', 'K8': 'Sıfır saat oranı',
                'K9': 'Güç sınırı', 'K10': 'Güneş baz profili'}


def _bold(sheet, value):
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    cell = WriteOnlyCell(sheet, value=value)
    cell.font = Font(bold=True)
    return cell


def _format(value, kind):
    if value is None:
        return '-'
    if kind == 'pct':
        return f'%{value * 100:.1f}'.replace('.', ',')
    if kind:
        return round(float(value), kind)
    return value


def _comparison_sheet(book, summary: dict, rows: pa.Table | None) -> None:
    sheet = book.create_sheet('Usulsüzlük Karşılaştırması')
    sheet.column_dimensions['A'].width = 44
    for letter in 'BCDEFGHIJK':
        sheet.column_dimensions[letter].width = 16
    sheet.append([_bold(sheet, 'Usulsüzlük kayıtları ile risk skoru (ister §9, §16)')])
    if not summary:
        sheet.append(['Seçili dönemlerde usulsüzlük kaydı yok (Ekran 1 · Usulsüzlük).'])
        return
    kinds = sorted(summary)
    sheet.append([_bold(sheet, 'Gösterge')] + [_bold(sheet, KIND_LABELS.get(k, k)) for k in kinds])
    for key, label, kind in COMPARISON_LABELS:
        sheet.append([label] + [_format(summary[k].get(key), kind) for k in kinds])
    sheet.append([])
    if rows is not None and rows.num_rows:
        sheet.append([_bold(sheet, 'Usulsüz tesisler')])
        columns = list(rows.column_names)
        sheet.append([_bold(sheet, HEADERS.get(c, c)) for c in columns])
        for row in rows.to_pylist():
            sheet.append([_cell(c, row[c]) for c in columns])


def _model_sheet(book, check_counts: dict, model_stats: pa.Table | None, notes: dict,
                 settings: dict) -> None:
    sheet = book.create_sheet('Model İstatistikleri')
    sheet.column_dimensions['A'].width = 36
    sheet.column_dimensions['B'].width = 60
    sheet.append([_bold(sheet, 'Kontrol'), _bold(sheet, 'Bulgu (tesis-ay)')])
    for check, title in CHECK_TITLES.items():
        sheet.append([f'{check} {title}', int(check_counts.get(check, 0))])
    sheet.append([])
    sheet.append([_bold(sheet, 'K6 Isolation Forest modelleri')])
    if model_stats is not None and model_stats.num_rows:
        columns = list(model_stats.column_names)
        sheet.append([_bold(sheet, HEADERS.get(c, c)) for c in columns])
        for row in model_stats.to_pylist():
            sheet.append([KIND_LABELS.get(row[c], row[c]) if c == 'kind' else row[c] for c in columns])
    else:
        sheet.append(['Model çalışmadı (veri az ya da scikit-learn yok).'])
    if notes:
        sheet.append([])
        sheet.append([_bold(sheet, 'Atlananlar / notlar')])
        for key, value in notes.items():
            sheet.append([key, value])
    if settings:
        sheet.append([])
        sheet.append([_bold(sheet, 'Ayarlar')])
        for key, value in settings.items():
            sheet.append([key, str(value)])


def write_excel(path: Path, *, summary: dict, risk: pa.Table, hourly_points: pa.Table,
                groups: pa.Table, companies: pa.Table, comparison: pa.Table | None = None,
                comparison_summary: dict | None = None, model_stats: pa.Table | None = None,
                check_counts: dict | None = None, model_notes: dict | None = None,
                settings: dict | None = None, baseline: pa.Table | None = None) -> None:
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
        _comparison_sheet(book, comparison_summary or {}, comparison)
        _model_sheet(book, check_counts or {}, model_stats, model_notes or {}, settings or {})
        if baseline is not None and baseline.num_rows:
            _sheet(book, 'Güneş Baz Profili', baseline)
        else:
            sheet = book.create_sheet('Güneş Baz Profili')
            sheet.append(['Güneş baz profili (K10) bu sonuçta yok: üretim seçilmemiş, kaynak Ekran 5, '
                          'K10 ağırlığı 0 ya da v0.1.53 öncesi sonuç.'])
        book.save(temporary)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
