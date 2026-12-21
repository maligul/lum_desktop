"""Offline, read-only selection of the exact saved runs used by merged view."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lum_app.config import AppConfig
from lum_app.errors import ConfigurationError, DatasetNotFoundError
from lum_app.paths import RootLayout, normalize_period
from lum_app.storage.catalog import RunCatalog, RunInfo
from lum_app.storage.query import ColumnInfo
from lum_app.storage.run_use import run_read_lease

ALLOWED_SUMMARY_DATASETS = frozenset({"production", "consumption", "irregularity"})


@dataclass(frozen=True, slots=True)
class MergeDiagnosticSources:
    period: str
    dataset: str
    summary_run_id: str
    meter_run_id: str
    meter_dataset: str
    summary_files: tuple[Path, ...]
    meter_files: tuple[Path, ...]
    summary_meter_id: str
    meter_meter_id: str
    summary_columns: tuple[ColumnInfo, ...] | None
    meter_columns: tuple[ColumnInfo, ...] | None
    raw_meter_files: tuple[Path, ...] | None


def _validate_run_id(value: str) -> str:
    if (not value or value in {".", ".."} or '/' in value or '\\' in value
            or ':' in value or Path(value).name != value):
        raise ConfigurationError("Çekim kimliği geçersiz; yalnız tek dosya adı kullanılabilir.")
    return value


def _safe_paths(layout: RootLayout, catalog: RunCatalog, run: RunInfo,
                dataset: str) -> tuple[Path, ...]:
    base = layout.root.resolve(strict=True)
    paths = catalog.share_files(run, dataset)      # validated against the shared root below
    result: list[Path] = []
    for path in paths:
        # Catalog simply joins file entries to root: independently constrain each path.
        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise ConfigurationError(
                f"Manifest dış konumda dosya içeriyor: {dataset}; kaynak reddedildi."
            ) from exc
        if not resolved.is_file():
            raise DatasetNotFoundError(f"Manifestte kayıtlı Parquet bulunamadı: {dataset} / {path.name}")
        if resolved.suffix.lower() != ".parquet":
            raise ConfigurationError("Manifestte Parquet dışı veri dosyası var.")
        result.append(path)
    return tuple(result)


def resolve_merge_sources(
    config: AppConfig,
    layout: RootLayout,
    *,
    period: str,
    dataset: str,
    summary_run_id: str,
    meter_run_id: str,
) -> MergeDiagnosticSources:
    """Read fixed manifest snapshots; never create a directory or substitute latest runs."""
    period = normalize_period(period)
    if dataset not in ALLOWED_SUMMARY_DATASETS:
        raise ConfigurationError("Özet türü production, consumption veya irregularity olmalı.")
    _validate_run_id(summary_run_id)
    _validate_run_id(meter_run_id)
    # Even if a manifest entry itself is a symlink, only read within the
    # canonical shared manifests directory. Never follow links outside it.
    shared_root = layout.root.resolve(strict=False)
    manifest_root = layout.run_manifests.resolve(strict=False)
    if not manifest_root.is_relative_to(shared_root):
        raise ConfigurationError('Ortak manifest klasörü kök dışında; manifest reddedildi.')
    for run_id in (summary_run_id, meter_run_id):
        item = layout.run_manifest_path(run_id)
        if item.exists() and not item.resolve(strict=False).is_relative_to(manifest_root):
            raise ConfigurationError('Manifest kök dışında bir dosyaya yönleniyor; erişim reddedildi.')
    catalog = RunCatalog(layout)
    summary = catalog.get(summary_run_id)
    meter = catalog.get(meter_run_id)
    for run, expected_group in ((summary, "monthly_summary"), (meter, "approved_meter")):
        if run.run_id != (summary_run_id if expected_group == "monthly_summary" else meter_run_id):
            raise ConfigurationError("Çekim manifest kimliği istenen run ID ile uyuşmuyor.")
        if run.group != expected_group:
            raise ConfigurationError(f"Çekim grubu beklenenden farklı: {run.group}; beklenen grup {expected_group}.")
        if run.period != period:
            raise ConfigurationError(
                f"Çekim dönemi uyuşmuyor: {run.group} / {run.period} != {period}. "
                f"Seçilen çekim için --period {run.period} kullanın; "
                "iki çekimin manifest dönemi aynı olmalıdır."
            )
        if run.status == "running":
            raise ConfigurationError("Çekim hâlen devam ediyor; tanılama için sabit snapshot gerekli.")
        if run.status not in {"success", "partial"}:
            raise ConfigurationError(f"Çekim tamamlanmış/kısmi değil: {run.status}.")
    # Same fallback as MergedPage.build_source_sql(): presence of normalized key wins.
    meter_dataset = (
        "approved_meter_normalized"
        if "approved_meter_normalized" in meter.datasets
        else "approved_meter"
    )
    summary_files = _safe_paths(layout, catalog, summary, dataset)
    meter_files = _safe_paths(layout, catalog, meter, meter_dataset)
    raw_meter_files = None
    if meter_dataset == "approved_meter_normalized" and "approved_meter" in meter.datasets:
        # The raw dataset is optional evidence for a source-filter hypothesis.
        # Losing its old files must not invalidate a valid normalized merge.
        # Path traversal/symlink outside the root still raises ConfigurationError.
        try:
            raw_meter_files = _safe_paths(layout, catalog, meter, "approved_meter")
        except DatasetNotFoundError:
            pass
    return MergeDiagnosticSources(
        period=period,
        dataset=dataset,
        summary_run_id=summary_run_id,
        meter_run_id=meter_run_id,
        meter_dataset=meter_dataset,
        summary_files=summary_files,
        meter_files=meter_files,
        summary_meter_id=config.columns.summary_meter_id,
        meter_meter_id=config.columns.approved_meter_id,
        summary_columns=catalog.resolve_columns((summary,), (dataset,)),
        meter_columns=catalog.resolve_columns((meter,), (meter_dataset,)),
        raw_meter_files=raw_meter_files,
    )


def _local_report_root(config: AppConfig, requested: Path | None) -> Path:
    """Refuse a shared/UNC report destination, including shared-root symlinks."""
    import os

    chosen = Path(requested) if requested is not None else config.local_cache / 'merge_diagnostics'
    # When Windows UNC paths are given explicitly, never issue report writes there.
    raw = str(chosen)
    if (os.name == 'nt' and (raw.startswith('\\\\') or raw.startswith('//'))):
        raise ConfigurationError('Rapor çıktısı yerel klasörde olmalı; ağ paylaşımı desteklenmez.')
    destination = chosen.expanduser().resolve(strict=False)
    shared = config.common_root.expanduser().resolve(strict=False)
    if destination == shared or destination.is_relative_to(shared):
        raise ConfigurationError('Rapor çıktısı ortak veri kökünün içinde olamaz; yerel klasör seçin.')
    if chosen.suffix.lower() in {'.parquet', '.json', '.csv'}:
        raise ConfigurationError('Çıktı bir dosya değil, yerel klasör olmalı.')
    return destination


def run_merge_diagnostic(
    config: AppConfig,
    *,
    period: str,
    dataset: str,
    summary_run_id: str,
    meter_run_id: str,
    output_root: Path | None = None,
    sample_size: int = 30,
    mask_sample: bool = True,
) -> dict[str, Path]:
    """Hold both input runs for the whole offline diagnostic, including export."""
    with run_read_lease(RootLayout(config.common_root), (summary_run_id, meter_run_id)):
        return _run_merge_diagnostic_impl(
            config, period=period, dataset=dataset,
            summary_run_id=summary_run_id, meter_run_id=meter_run_id,
            output_root=output_root, sample_size=sample_size, mask_sample=mask_sample,
        )


def _run_merge_diagnostic_impl(
    config: AppConfig,
    *,
    period: str,
    dataset: str,
    summary_run_id: str,
    meter_run_id: str,
    output_root: Path | None = None,
    sample_size: int = 30,
    mask_sample: bool = True,
) -> dict[str, Path]:
    """Diagnose explicitly chosen historical runs entirely offline, without mutation."""
    import shutil
    import tempfile

    from lum_app.storage.merge_diagnostic_output import write_merge_diagnostic_reports
    from lum_app.storage.merge_diagnostic_rules import (
        build_hypothesis_details_sql,
        build_unmatched_sql,
        measure_baseline,
        summarize_hypotheses,
    )
    from lum_app.storage.query import QueryEngine

    if not 20 <= sample_size <= 50:
        raise ConfigurationError('Örnek satır sayısı 20-50 arasında olmalı.')
    report_root = _local_report_root(config, output_root)
    layout = RootLayout(config.common_root)
    sources = resolve_merge_sources(
        config, layout,
        period=period, dataset=dataset,
        summary_run_id=summary_run_id, meter_run_id=meter_run_id,
    )
    engine = QueryEngine(threads=config.desktop.query_threads, schema_cache_dir=None)
    summary_sql = engine.parquet_source_with_columns(sources.summary_files, sources.summary_columns)
    # Diagnose exactly the same virtual meter-ID fallback as screen 3.
    summary_sql = engine.summary_with_meter_fallback(
        summary_sql,
        meter_column=sources.summary_meter_id,
        eic_columns=(
            config.columns.production_eic if sources.dataset == 'production'
            else config.columns.consumption_eic,
            'uniqueId', 'eic', 'etsoCode', 'uniqueId/eic',
        ),
    )
    meter_sql = engine.parquet_source_with_columns(sources.meter_files, sources.meter_columns)
    raw_sql = None
    if sources.raw_meter_files:
        raw_columns = RunCatalog(layout).resolve_columns(
            (RunCatalog(layout).get(meter_run_id),), ('approved_meter',)
        )
        raw_sql = engine.parquet_source_with_columns(sources.raw_meter_files, raw_columns)
    # All created paths are local report scratch; manifest/data directories stay unchanged.
    report_root.mkdir(parents=True, exist_ok=True)
    local_scratch = Path(tempfile.mkdtemp(prefix='.merge-sql-temp-', dir=report_root))
    try:
        with engine.connect() as conn:
            # Let DuckDB spill large GROUP BY / COPY operations to the local disk.
            spill = local_scratch / 'duckdb'
            spill.mkdir()
            quoted = "'" + str(spill).replace("'", "''") + "'"
            conn.execute(f'SET temp_directory = {quoted}')
            baseline = measure_baseline(
                engine, conn,
                summary_sql=summary_sql, meter_sql=meter_sql,
                summary_meter_id=sources.summary_meter_id,
                meter_meter_id=sources.meter_meter_id,
            )
            unmatched_sql = build_unmatched_sql(
                summary_sql, meter_sql,
                summary_meter_id=sources.summary_meter_id,
                meter_meter_id=sources.meter_meter_id,
            )
            details_sql = build_hypothesis_details_sql(
                engine,
                summary_sql=summary_sql, meter_sql=meter_sql,
                unmatched_sql=unmatched_sql,
                summary_meter_id=sources.summary_meter_id,
                meter_meter_id=sources.meter_meter_id,
                raw_meter_sql=raw_sql,
                alternative_columns=(config.columns.production_eic,
                                     config.columns.consumption_eic, 'uniqueId', 'eic'),
            )
            hypotheses = summarize_hypotheses(conn, details_sql)
            if hypotheses['unmatched_rows'] != baseline['unmatched_summary_rows']:
                raise ValueError(
                    'Baz eşleşmeyen satır sayısı ve hipotez ayrıntısı uyuşmuyor; '
                    'kaynak/manifest değişmiş olabilir.'
                )
            catalog = RunCatalog(layout)
            warnings: list[str] = []
            if catalog.get(summary_run_id).status == 'partial':
                warnings.append('summary_run_partial')
            if catalog.get(meter_run_id).status == 'partial':
                warnings.append('meter_run_partial')
            if sources.meter_dataset != 'approved_meter_normalized':
                warnings.append('normalized_data_not_available')
            summary = {
                'period': sources.period,
                'dataset': sources.dataset,
                'summary_run_id': sources.summary_run_id,
                'meter_run_id': sources.meter_run_id,
                'meter_dataset': sources.meter_dataset,
                'summary_meter_id': sources.summary_meter_id,
                'meter_meter_id': sources.meter_meter_id,
                'baseline': baseline,
                'hypotheses': hypotheses,
                'warnings': warnings,
            }
            return write_merge_diagnostic_reports(
                conn, summary=summary, details_sql=details_sql,
                output_root=report_root, sample_size=sample_size,
                mask_sample=mask_sample,
            )
    finally:
        shutil.rmtree(local_scratch, ignore_errors=True)
