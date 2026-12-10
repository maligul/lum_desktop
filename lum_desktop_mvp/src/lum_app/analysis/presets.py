"""Ready-made analyses ("Hazır tarifler", v0.1.43).

Plain analysis definitions, not special code paths: once loaded they can be
edited and saved like any analysis. Keys follow the real schemas
(08.12.2026 schema dump); the join audit shows whether they match in practice.
"""
from __future__ import annotations

from typing import Callable, Iterable

from lum_app.analysis.sources import available_periods
from lum_app.analysis.spec import (
    AnalysisSpec, CalcColumn, JoinStep, KeyPair, SourceSpec, TableSpec,
)
from lum_app.storage.catalog import RunInfo


def _newest_common(runs: list[RunInfo], sources: Iterable[SourceSpec]) -> str | None:
    sets = [set(available_periods(runs, s.kind, s.group, s.dataset)) for s in sources]
    common = set.intersection(*sets) if sets else set()
    return max(common) if common else None


def _summary_meter(dataset: str, value: str) -> Callable[[str], AnalysisSpec]:
    def build(period: str) -> AnalysisSpec:
        return AnalysisSpec(
            tables=[TableSpec('Özet', SourceSpec('dataset', 'monthly_summary', dataset, (period,))),
                    TableSpec('Sayaç', SourceSpec('dataset', 'approved_meter',
                                                  'approved_meter_normalized', (period,)))],
            joins=[JoinStep('Sayaç', 'left', [KeyPair('Özet.meterId', 'meterId', 'number')])],
            calcs=[CalcColumn('Fark (Özet - Sayaç)',
                              f'[Özet.{value}] - SAYIYAÇEVİR([Sayaç.{value}])')],
        )
    return build


def _hourly_4_5(period: str) -> AnalysisSpec:
    return AnalysisSpec(
        tables=[TableSpec('S4', SourceSpec('dataset', 'hourly_detail', 'consumption', (period,))),
                TableSpec('S5', SourceSpec('dataset', 'approved_meter_hourly_other', 'meter_hourly',
                                           (period,)))],
        joins=[JoinStep('S5', 'left', [KeyPair('S4.eic', 'meterEic', 'text'),
                                       KeyPair('S4.effectiveDate', 'effectiveDate', 'hour')])],
        calcs=[CalcColumn('Saat', 'SAAT([S4.effectiveDate])'),
               CalcColumn('Fark (4 - 5)', '[S4.withdrawal] - SAYIYAÇEVİR([S5.withdrawal])')],
    )


PRESETS: dict[str, tuple[Callable[[str], AnalysisSpec], tuple[SourceSpec, ...]]] = {
    '1+2 Özet Üretim ⟷ Onaylı Sayaç (meterId)': (
        _summary_meter('production', 'supply'),
        (SourceSpec('dataset', 'monthly_summary', 'production'),
         SourceSpec('dataset', 'approved_meter', 'approved_meter_normalized'))),
    '1+2 Özet Tüketim ⟷ Onaylı Sayaç (meterId)': (
        _summary_meter('consumption', 'withdrawal'),
        (SourceSpec('dataset', 'monthly_summary', 'consumption'),
         SourceSpec('dataset', 'approved_meter', 'approved_meter_normalized'))),
    '4+5 Saatlik Tüketim ⟷ Onaylı Sayaç Saatlik (EIC + saat)': (
        _hourly_4_5,
        (SourceSpec('dataset', 'hourly_detail', 'consumption'),
         SourceSpec('dataset', 'approved_meter_hourly_other', 'meter_hourly'))),
}


def preset_names() -> list[str]:
    return list(PRESETS)


def build_preset(name: str, runs: Iterable[RunInfo]) -> tuple[AnalysisSpec | None, str]:
    """(definition for the newest period all its sources share, message)."""
    builder, sources = PRESETS[name]
    period = _newest_common(list(runs), sources)
    if period is None:
        return None, 'Bu tarifin kaynakları için ortak dönem bulunamadı (önce verileri çekin).'
    return builder(period), f'{period} dönemiyle yüklendi; dönemi Tablolar sekmesinden değiştirebilirsiniz.'
