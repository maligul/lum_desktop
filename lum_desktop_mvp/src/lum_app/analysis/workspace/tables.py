"""The analysable tables (group, dataset) with their screen labels (v0.1.46)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TableRef:
    group: str
    dataset: str
    label: str


TABLES: tuple[TableRef, ...] = (
    TableRef('monthly_summary', 'production', 'Ekran 1 · Aylık Üretim'),
    TableRef('monthly_summary', 'consumption', 'Ekran 1 · Aylık Tüketim'),
    TableRef('monthly_summary', 'irregularity', 'Ekran 1 · Usulsüzlük'),
    TableRef('monthly_summary', 'tax_groups', 'Ekran 1 · VKN/Grup Listesi'),
    TableRef('monthly_summary', 'errors', 'Ekran 1 · Hatalar'),
    TableRef('approved_meter', 'approved_meter', 'Ekran 2 · Onaylı Sayaç (ham)'),
    TableRef('approved_meter', 'approved_meter_normalized', 'Ekran 2 · Onaylı Sayaç (normalize)'),
    TableRef('approved_meter', 'input_rejects', 'Ekran 2 · Reddedilen Girdiler'),
    TableRef('approved_meter', 'errors', 'Ekran 2 · Hatalar'),
    TableRef('hourly_detail', 'production', 'Ekran 4 · Saatlik Üretim'),
    TableRef('hourly_detail', 'consumption', 'Ekran 4 · Saatlik Tüketim'),
    TableRef('hourly_detail', 'errors', 'Ekran 4 · Hatalar'),
    TableRef('approved_meter_hourly_other', 'meter_hourly', 'Ekran 5 · Onaylı Sayaç Saatlik'),
    TableRef('approved_meter_hourly', 'meter_hourly', 'Ekran 5 · Onaylı Sayaç Saatlik (seçili sayaçlar)'),
    TableRef('approved_meter_hourly_other', 'errors', 'Ekran 5 · Hatalar'),
    TableRef('approved_meter_phase_hourly', 'meter_hourly', 'Ekran 6 · Üç Zamanlı'),
    TableRef('approved_meter_phase_hourly', 'errors', 'Ekran 6 · Hatalar'),
)


def table_by_key(group: str, dataset: str) -> TableRef:
    for table in TABLES:
        if (table.group, table.dataset) == (group, dataset):
            return table
    return TableRef(group, dataset, f'{group}/{dataset}')
