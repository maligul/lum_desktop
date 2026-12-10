"""Analysis sources: the same files and rules the screens use, over many periods.

* monthly/approved meter groups: the newest finished run of each period;
* hourly groups: every run of the period, newest row per source (screen 4–6
  "güncel görünüm");
* ``merge12``: screen 3's summary ⟷ approved meter join, per period.
Several periods are stacked with ``UNION ALL BY NAME``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from lum_app.analysis.spec import SourceSpec
from lum_app.config import AppConfig
from lum_app.errors import DatasetNotFoundError
from lum_app.storage.catalog import RunCatalog, RunInfo
from lum_app.storage.query import QueryEngine

GROUP_LABELS = {
    'monthly_summary': '1 LÜM Özet',
    'approved_meter': '2 Onaylı Sayaç',
    'hourly_detail': '4 Saatlik Detay',
    'approved_meter_hourly_other': '5 Onaylı Sayaç Saatlik',
    'approved_meter_phase_hourly': '6 Tek/Üç Zamanlı Sayaç',
    'approved_meter_hourly': 'Onaylı Sayaç Saatlik (eski)',
}
DATASET_LABELS = {
    'production': 'Üretim', 'consumption': 'Tüketim', 'irregularity': 'Usulsüzlük',
    'tax_groups': 'Vergi grupları', 'approved_meter': 'Ham servis kayıtları',
    'approved_meter_normalized': 'Normalize kayıtlar', 'meter_hourly': 'Saatlik okumalar',
}
HOURLY_GROUPS = frozenset({'hourly_detail', 'approved_meter_hourly_other',
                           'approved_meter_phase_hourly', 'approved_meter_hourly'})
_SKIP_DATASETS = frozenset({'errors'})
MERGE_DATASETS = ('production', 'consumption', 'irregularity')


@dataclass(frozen=True)
class SourceOption:
    kind: str
    group: str
    dataset: str
    label: str


def source_label(spec: SourceSpec) -> str:
    dataset = DATASET_LABELS.get(spec.dataset, spec.dataset)
    if spec.kind == 'merge12':
        return f'1+2 Birleşik (Özet {dataset} + Onaylı Sayaç)'
    return f'{GROUP_LABELS.get(spec.group, spec.group)} – {dataset}'


def available_sources(runs: Iterable[RunInfo]) -> list[SourceOption]:
    runs = list(runs)
    pairs = sorted({(r.group, d) for r in runs for d in r.datasets if d not in _SKIP_DATASETS},
                   key=lambda p: (GROUP_LABELS.get(p[0], 'z' + p[0]), p[1]))
    options = [SourceOption('dataset', g, d, source_label(SourceSpec('dataset', g, d)))
               for g, d in pairs]
    groups = {r.group for r in runs}
    if {'monthly_summary', 'approved_meter'} <= groups:
        for dataset in MERGE_DATASETS:
            if ('monthly_summary', dataset) in pairs:
                options.append(SourceOption('merge12', 'monthly_summary', dataset,
                                            source_label(SourceSpec('merge12', 'monthly_summary', dataset))))
    return options


def _periods(runs: Iterable[RunInfo], group: str, dataset: str) -> set[str]:
    return {r.period for r in runs if r.group == group and dataset in r.datasets}


def available_periods(runs: Iterable[RunInfo], kind: str, group: str, dataset: str) -> list[str]:
    runs = list(runs)
    periods = _periods(runs, group, dataset)
    if kind == 'merge12':
        periods &= {r.period for r in runs if r.group == 'approved_meter'}
    return sorted(periods, reverse=True)


def _newest(runs: Sequence[RunInfo]) -> RunInfo:
    return max(runs, key=lambda r: (r.extracted_at or '', r.run_id))


def merged_summary_meter_sql(engine: QueryEngine, catalog: RunCatalog, config: AppConfig,
                             summary_run: RunInfo, meter_run: RunInfo, dataset: str) -> str:
    """Screen 3 join (shared with MergedPage so both stay identical)."""
    summary_sql = engine.parquet_source_with_columns(
        catalog.files(summary_run, dataset),
        catalog.resolve_columns([summary_run], (dataset,)),
    )
    # Historical summaries may contain an EIC but an empty meterId; derived in the query only.
    summary_sql = engine.summary_with_meter_fallback(
        summary_sql,
        meter_column=config.columns.summary_meter_id,
        eic_columns=(
            config.columns.production_eic if dataset == 'production'
            else config.columns.consumption_eic,
            'uniqueId', 'eic', 'etsoCode', 'uniqueId/eic',
        ),
    )
    meter_dataset = ('approved_meter_normalized' if 'approved_meter_normalized' in meter_run.datasets
                     else 'approved_meter')
    meter_sql = engine.parquet_source_with_columns(
        catalog.files(meter_run, meter_dataset),
        catalog.resolve_columns([meter_run], (meter_dataset,)),
    )
    return engine.merged_source(
        summary_sql, meter_sql,
        summary_meter_id=config.columns.summary_meter_id,
        meter_meter_id=config.columns.approved_meter_id,
    )


def _plan(spec: SourceSpec, catalog: RunCatalog) -> list[tuple[str, list[RunInfo], RunInfo | None]]:
    """Per period: (period, runs of the source, approved meter run for merge12)."""
    if not spec.kind or not spec.group or not spec.dataset:
        raise DatasetNotFoundError('Önce bir veri kaynağı seçin.')
    if not spec.periods:
        raise DatasetNotFoundError('En az bir dönem seçin.')
    plan = []
    for period in spec.periods:
        runs = [r for r in catalog.list_runs(group=spec.group, period=period)
                if spec.dataset in r.datasets]
        if not runs:
            raise DatasetNotFoundError(
                f'{period} dönemi için {source_label(spec)} verisi bulunamadı.')
        meter = None
        if spec.kind == 'merge12':
            meters = catalog.list_runs(group='approved_meter', period=period)
            if not meters:
                raise DatasetNotFoundError(f'{period} dönemi için onaylı sayaç çekimi bulunamadı.')
            meter = _newest(meters)
            runs = [_newest(runs)]
        elif spec.group in HOURLY_GROUPS:
            runs = sorted(runs, key=lambda r: (r.extracted_at or '', r.run_id))
        else:
            runs = [_newest(runs)]
        plan.append((period, runs, meter))
    return plan


def resolve_run_ids(spec: SourceSpec, catalog: RunCatalog) -> tuple[str, ...]:
    """Run ids to lease before building the source (memory-only with a GUI catalog)."""
    ids: list[str] = []
    for _period, runs, meter in _plan(spec, catalog):
        ids += [r.run_id for r in runs] + ([meter.run_id] if meter else [])
    return tuple(dict.fromkeys(ids))


def build_source(spec: SourceSpec, catalog: RunCatalog, engine: QueryEngine,
                 config: AppConfig) -> tuple[str, tuple[str, ...]]:
    """(SQL, run ids used). Call inside run_read_lease(run ids) for queries."""
    parts: list[str] = []
    run_ids: list[str] = []
    datasets = (spec.dataset,)
    for _period, runs, meter in _plan(spec, catalog):
        if meter is not None:
            parts.append(merged_summary_meter_sql(engine, catalog, config, runs[0], meter, spec.dataset))
            run_ids += [runs[0].run_id, meter.run_id]
        elif spec.group in HOURLY_GROUPS:
            raw = engine.parquet_source_with_columns(
                catalog.resolve_files(runs, datasets), catalog.resolve_columns(runs, datasets))
            parts.append(engine.latest_per_source(raw))
            run_ids += [r.run_id for r in runs]
        else:
            parts.append(engine.parquet_source_with_columns(
                catalog.resolve_files(runs, datasets), catalog.resolve_columns(runs, datasets)))
            run_ids.append(runs[0].run_id)
    if len(parts) == 1:
        return parts[0], tuple(run_ids)
    union = ' UNION ALL BY NAME '.join(f'SELECT * FROM ({part}) AS _lum_p{i}'
                                       for i, part in enumerate(parts))
    return union, tuple(run_ids)
