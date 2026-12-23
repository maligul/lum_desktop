"""Risk run orchestration (v0.1.49): features period by period, then checks and scoring.

Results go to ``<local_cache>/risk/<result_id>/``: features, findings, risk, groups,
companies, night_points (.parquet) and run.json. İptal stops at once (status
'iptal'); Güvenli durdur finishes the current period and keeps what is done
(status 'kısmi').
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from lum_app.atomic import atomic_write_json
from lum_app.errors import QueryCancelledError
from lum_app.risk.checks import run_checks
from lum_app.risk.baseline import baseline_summary, solar_baseline
from lum_app.risk.regions import add_distribution_region, approved_company_cities
from lum_app.risk.features import add_baseline, add_mom_ratio, build_period_features, monthly_totals, night_points
from lum_app.risk.features_approved import build_period_features_approved
from lum_app.risk.irregularity import check_irregularity_similarity, combine, irregular_meters
from lum_app.risk.model import check_isolation_forest
from lum_app.risk.scoring import (
    company_findings,
    facility_risk,
    group_summary,
    irregularity_comparison,
)
from lum_app.storage.query import QueryCancel

OUTPUTS = ('features', 'findings', 'risk', 'groups', 'companies', 'night_points', 'history', 'irregular',
           'model_stats', 'comparison',
           'baseline_summary')


@dataclass
class RiskContext:
    run_catalog: Any
    engine: Any
    config: Any
    snapshot: Mapping
    common_fields: Mapping
    layout: Any


@dataclass
class RiskRun:
    result_id: str
    kinds: tuple[str, ...]
    periods: tuple[str, ...]
    done_periods: tuple[str, ...] = ()
    status: str = 'çalışıyor'
    settings: dict = field(default_factory=dict)
    started_at: str = ''
    finished_at: str = ''
    skips: dict = field(default_factory=dict)
    message: str = ''
    scope: str = 'all'          # production scope: all | roof (40Z) | land (tesisat no)
    source: str = 'lum'         # lum (Ekran 4) | approved (Ekran 5)
    history_periods: tuple[str, ...] = ()   # v0.1.51: lookback months (K5 "before"), never scored
    comparison: dict = field(default_factory=dict)   # v0.1.51: {kind: irregularity comparison numbers}
    active: dict = field(default_factory=dict)       # v0.1.52: {'K5': [kinds], 'K6': [kinds]} that ran

    @classmethod
    def from_dict(cls, raw: dict) -> 'RiskRun':
        return cls(raw['result_id'], tuple(raw['kinds']), tuple(raw['periods']),
                   tuple(raw.get('done_periods', ())), raw.get('status', ''), raw.get('settings', {}),
                   raw.get('started_at', ''), raw.get('finished_at', ''), raw.get('skips', {}),
                   raw.get('message', ''), raw.get('scope', 'all'), raw.get('source', 'lum'),
                   tuple(raw.get('history_periods', ())), raw.get('comparison', {}),
                   raw.get('active', {}))


def _folder(cache_dir: Path, result_id: str) -> Path:
    return Path(cache_dir) / 'risk' / result_id


# Results being computed in this process. A 'çalışıyor' result not in here was left behind by a
# closed program (23.12: it stayed 'çalışıyor' in Önceki sonuçlar forever).
_ACTIVE: set[str] = set()


def _save(run: RiskRun, cache_dir: Path) -> None:
    folder = _folder(cache_dir, run.result_id)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_json(folder / 'run.json', asdict(run))


def _shift(period: str, months: int) -> str:
    year, month = int(period[:4]), int(period[5:7])
    index = year * 12 + (month - 1) + months
    return f'{index // 12:04d}-{index % 12 + 1:02d}'


def _concat(tables: list[pa.Table]) -> pa.Table:
    tables = [t for t in tables if t.num_rows]
    if not tables:
        return None
    return pa.concat_tables(tables, promote_options='permissive')


class _CancelFlag:
    """threading.Event-like view of a QueryCancel (for the mirror copy loop)."""

    def __init__(self, cancel: QueryCancel) -> None:
        self._cancel = cancel

    def is_set(self) -> bool:
        return bool(self._cancel.cancelled)


# 22.12: Ekran 1 Usulsüzlük (K5) was missing here and read over SMB (572 s on real data).
MIRROR_TABLES = (('hourly_detail', None), ('monthly_summary', None), ('monthly_summary', 'irregularity'),
                 ('approved_meter', 'approved_meter'))
APPROVED_MIRROR_TABLES = (('approved_meter_hourly_other', 'meter_hourly'), ('approved_meter_hourly', 'meter_hourly'),
                          ('monthly_summary', None), ('monthly_summary', 'irregularity'),
                          ('approved_meter', 'approved_meter'))
SOURCES = ('lum', 'approved')


def mirror_period(mirror, context: RiskContext, period: str, kinds, cancel: QueryCancel,
                  progress: Callable[[int, int, str], None], tables=MIRROR_TABLES, lease: bool = True) -> None:
    """Copy the runs one period needs to the local mirror (hourly: all runs; others: newest)."""
    if mirror is None:
        return
    for group, dataset in tables:
        datasets = [dataset] if dataset else list(kinds)
        runs = [r for r in context.run_catalog.list_runs(group=group, period=period)
                if any(d in r.datasets for d in datasets)]
        if not runs:
            continue
        if group != 'hourly_detail' and not group.startswith('approved_meter_hourly'):
            runs = [max(runs, key=lambda r: (r.extracted_at or '', r.run_id))]
        result = mirror.ensure(context.run_catalog, context.layout, runs, datasets,
                               cancel=_CancelFlag(cancel), progress=progress, lease=lease)
        if result.cancelled or cancel.cancelled:
            raise QueryCancelledError('Sorgu iptal edildi')


def run_risk(kinds, periods, *, context: RiskContext, cache_dir: Path, cancel: QueryCancel,
             stop_flag: threading.Event, progress: Callable[[str, int, int], None],
             settings=None, mirror='default', scope: str = 'all', source: str = 'lum') -> RiskRun:
    settings = settings or context.config.risk
    if mirror == 'default':
        from lum_app.storage.mirror import default_mirror
        mirror = default_mirror()
    periods = tuple(sorted(periods))
    now = datetime.now()
    if scope not in SCOPES:
        raise ValueError(f'Bilinmeyen kapsam: {scope}')
    if source not in SOURCES:
        raise ValueError(f'Bilinmeyen veri kaynağı: {source}')
    if source == 'approved':
        scope = 'roof'          # approved hourly data exists only for 40Z (rooftop) meters
    builder = build_period_features_approved if source == 'approved' else build_period_features
    tables = APPROVED_MIRROR_TABLES if source == 'approved' else MIRROR_TABLES
    unmatched: dict[str, int] = {}
    run = RiskRun(f'{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}', tuple(kinds), periods,
                  settings=_settings_dict(settings), started_at=now.isoformat(timespec='seconds'),
                  scope=scope, source=source)
    _save(run, cache_dir)
    _ACTIVE.add(run.result_id)
    try:
        return _run(run, kinds, periods, context=context, cache_dir=cache_dir, cancel=cancel,
                    stop_flag=stop_flag, progress=progress, settings=settings, mirror=mirror, scope=scope,
                    source=source, builder=builder, tables=tables, unmatched=unmatched)
    except Exception as exc:
        run.status, run.message = 'hata', f'{type(exc).__name__}: {exc}'
        run.finished_at = datetime.now().isoformat(timespec='seconds')
        _save(run, cache_dir)
        raise
    finally:
        _ACTIVE.discard(run.result_id)


def _run(run, kinds, periods, *, context, cache_dir, cancel, stop_flag, progress, settings, mirror, scope,
         source, builder, tables, unmatched):
    folder = _folder(cache_dir, run.result_id)
    common = dict(run_catalog=context.run_catalog, engine=context.engine, config=_config(context, settings),
                  snapshot=context.snapshot, common_fields=context.common_fields, layout=context.layout)
    # v0.1.51: K5 compares each month with up to k5_before_months earlier months
    wanted_history = (sorted({_shift(p, -k) for p in periods
                              for k in range(1, int(settings.k5_before_months) + 1)} - set(periods))
                      if _weight_on(settings, 'K5') else [])
    total = len(periods) + len(wanted_history) + 1
    feature_tables: list[pa.Table] = []
    history_tables: list[pa.Table] = []

    def build(period: str, index: int, label: str) -> list[pa.Table]:
        mirror_period(mirror, context, period, run.kinds, cancel,
                      lambda done, size, _t: progress(
                          f'{period}: yerele alınıyor {done / 1e6:.0f}/{size / 1e6:.0f} MB', index, total),
                      tables=tables)
        progress(f'{period}: {label}', index, total)
        built = []
        for kind in run.kinds:
            table = _cached_features(cache_dir, context, settings, source, kind, period,
                                     lambda k=kind: builder(k, period, cancel=cancel, **common))
            if source == 'approved':
                unmatched[kind] = unmatched.get(kind, 0) + int(
                    (table.schema.metadata or {}).get(b'lum_unmatched', b'0'))
            if table.num_rows:
                built.append(table)
        return built

    try:
        for index, period in enumerate(periods):
            if stop_flag.is_set():
                break
            feature_tables += build(period, index, 'değişkenler hesaplanıyor')
            run.done_periods = run.done_periods + (period,)
            progress(f'{period}: tamam', index + 1, total)
        missing_history = []
        for offset, period in enumerate(wanted_history):
            if stop_flag.is_set() or not run.done_periods:
                break
            index = len(periods) + offset
            built = build(period, index, 'geçmiş ay değişkenleri (K5)')
            if built:
                history_tables += built
                run.history_periods = run.history_periods + (period,)
            else:
                missing_history.append(period)
        features = _concat(feature_tables)
        if features is None:
            run.status, run.message = 'tamam', 'Seçili dönemlerde saatlik veri yok.'
            run.finished_at = datetime.now().isoformat(timespec='seconds')
            _save(run, cache_dir)
            progress('Bitti: veri yok', total, total)
            return run
        features, monthly_filter = _apply_scope(context.engine, features, scope)
        if features is None:
            run.status, run.message = 'tamam', 'Seçili kapsamda tesis yok.'
            run.finished_at = datetime.now().isoformat(timespec='seconds')
            _save(run, cache_dir)
            progress('Bitti: kapsamda tesis yok', total, total)
            return run
        # v0.1.54: 21 distribution regions (OSB / BÖLGE MÜDÜRLÜĞÜ → ED of their city)
        progress('Dağıtım bölgeleri (Ekran 2 kurum → şehir → ED)', len(run.done_periods), total)
        cities = approved_company_cities(run.done_periods, cancel=cancel, **common)
        features, region_info = add_distribution_region(context.engine, features, cities)
        # v0.1.53/54 K10: solar plants vs their class in their region, per day and hour (LÜM only)
        if 'production' in run.kinds and source == 'lum' and _weight_on(settings, 'K10'):
            baselines = []
            regions = features.filter(pc.equal(features.column('kind'), 'production')).select(
                ['meter', 'distribution_region'])
            for period in run.done_periods:
                progress(f'{period}: güneş baz profili (K10)', len(run.done_periods), total)
                baselines.append(solar_baseline(period, settings=settings, cancel=cancel, regions=regions,
                                                **common))
            features = add_baseline(context.engine, features, _concat(baselines))
        progress('Kontroller çalışıyor', len(run.done_periods), total)
        lookback = sorted({_shift(p, -k) for p in run.done_periods + run.history_periods
                           for k in range(0, 13)})
        monthly = _concat([monthly_totals(kind, lookback, cancel=cancel, **common) for kind in run.kinds])
        if monthly is None:
            monthly = monthly_totals(run.kinds[0], (), **common)
        monthly = _filter(context.engine, monthly, monthly_filter)
        features = add_mom_ratio(context.engine, features, monthly)
        history = _concat(history_tables)
        if history is not None:
            history, _ = _apply_scope(context.engine, history, scope)
        history = (add_mom_ratio(context.engine, history, monthly) if history is not None
                   else features.schema.empty_table())
        # v0.1.55.post1 (23.12): a check with weight 0 cannot change the score, so it is not run
        from lum_app.risk.checks import CHECKS
        skipped = [key for key in (*CHECKS, 'K5', 'K6') if not _weight_on(settings, key)]
        findings, skips = run_checks(context.engine, features, monthly, settings,
                                     checks=[key for key in CHECKS if key not in skipped])
        # v0.1.51: K5 (irregularity similarity) and K6 (Isolation Forest)
        progress('Usulsüzlük kayıtları okunuyor (K5)', len(run.done_periods), total)
        pool = combine(features, history)
        irregular, irregular_stats = irregular_meters(run.done_periods + run.history_periods, pool,
                                                      cancel=cancel, **common)
        active: dict[str, set] = {}
        extra = []
        if _weight_on(settings, 'K5'):
            k5, k5_skips, k5_info = check_irregularity_similarity(context.engine, features, history,
                                                                  irregular, settings)
            minimum = int(settings.k5_min_signatures)
            active['K5'] = {k for k, n in k5_info['signatures'].items() if n >= minimum}
            skips['K5'] = {**k5_skips, 'usulsüzlük_kaydı': irregular_stats['records'],
                           'tesisi_bulunamayan_kayıt': irregular_stats['groups_without_meter'],
                           'usulsüz_örnek': k5_info['signatures']}
            extra.append(k5)
        if _weight_on(settings, 'K6'):
            progress('Isolation Forest (K6)', len(run.done_periods), total)
            k6, k6_skips, model_stats = check_isolation_forest(features, settings)
            active['K6'] = set(model_stats.column('kind').to_pylist())
            skips['K6'] = k6_skips
            extra.append(k6)
        else:
            from lum_app.risk.model import _empty_stats
            model_stats = _empty_stats()
        if extra:
            findings = pa.concat_tables([findings] + [t.cast(findings.schema) for t in extra])
        run.active = {k: sorted(v) for k, v in active.items()}
        risk = facility_risk(context.engine, findings, features, settings, active=active)
        run.comparison, comparison = irregularity_comparison(context.engine, risk, irregular, settings)
        groups = group_summary(context.engine, risk, settings)
        companies = company_findings(context.engine, findings)
        night_meters = {}
        for row in findings.select(['kind', 'meter', 'period', 'check']).to_pylist():
            if row['check'] == 'K1':
                night_meters.setdefault(row['period'], set()).add(row['meter'])
        progress('Gece saatleri hazırlanıyor (Excel · Saatlik Anomaliler)', len(run.done_periods), total)
        points = _concat([night_points(p, m, cancel=cancel, **common) for p, m in night_meters.items()]) \
            or night_points(periods[0], (), **common)
        progress('Sonuçlar kaydediliyor', len(run.done_periods), total)
        for name, table in (('features', features), ('findings', findings), ('risk', risk),
                            ('groups', groups), ('companies', companies), ('night_points', points),
                            ('history', history), ('irregular', irregular), ('model_stats', model_stats),
                            ('comparison', comparison),
                            ('baseline_summary', baseline_summary(context.engine, features, settings))):
            pq.write_table(table, folder / f'{name}.parquet')
        if source == 'approved':
            skips['onaylı_lümde_yok'] = unmatched
        if missing_history:
            skips['geçmiş_ay_yok'] = missing_history
        skips['bölge'] = {'ED': region_info['ed'], **{f'eşlenen_{k}': v for k, v in region_info['mapped'].items()},
                          'eşlenemeyen': len(region_info['unmapped'])}
        skips['ağırlığı_0'] = skipped
        run.skips = skips
        run.status = 'tamam' if run.done_periods == periods else 'kısmi'
    except QueryCancelledError:
        run.status, run.message = 'iptal', 'Kullanıcı iptal etti.'
    run.finished_at = datetime.now().isoformat(timespec='seconds')
    _save(run, cache_dir)
    progress('Bitti' if run.status != 'iptal' else 'İptal edildi', total, total)
    return run


# v0.1.55 (23.12): a re-run with the same data rebuilt every month. Features depend only on the
# fetched runs and these settings, so they are kept on this computer and reused.
FEATURE_SETTINGS = ('night_hours', 'production_value', 'consumption_value', 'installed_power', 'contract_power',
                    'city_column', 'solar_source_types', 'power_over_tolerance', 'power_cap_tolerance')
FEATURE_CACHE_KEEP = 120


def _feature_key(context, settings, source: str, kind: str, period: str) -> str:
    import hashlib

    import lum_app
    runs = []
    for group in ('hourly_detail', 'monthly_summary', 'approved_meter', 'approved_meter_hourly_other',
                  'approved_meter_hourly'):
        for item in context.run_catalog.list_runs(group=group, period=period):
            runs.append((group, item.run_id, item.status, str(item.finished_at)))
    parts = {'v': lum_app.__version__, 'source': source, 'kind': kind, 'period': period, 'runs': sorted(runs),
             'settings': {name: getattr(settings, name) for name in FEATURE_SETTINGS}}
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:32]


def _cached_features(cache_dir, context, settings, source, kind, period, build) -> pa.Table:
    folder = Path(cache_dir) / 'risk' / '_features'
    path = folder / f'{_feature_key(context, settings, source, kind, period)}.parquet'
    if path.is_file():
        try:
            table = pq.read_table(path)
            os.utime(path)                                    # recently used: kept by the pruning
            return table
        except (OSError, pa.ArrowInvalid):
            pass
    table = build()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix('.part')
        pq.write_table(table, partial)
        os.replace(partial, path)
        files = sorted(folder.glob('*.parquet'), key=lambda item: item.stat().st_mtime, reverse=True)
        for old in files[FEATURE_CACHE_KEEP:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass                                                  # the cache is an optimisation only
    return table


def _weight_on(settings, check: str) -> bool:
    return float(settings.weights.get(check, 0.0)) > 0


SCOPES = ('all', 'roof', 'land')
EIC_PATTERN = "regexp_full_match(upper(meter), '40[A-Z][0-9A-Z-]{13}')"


def _filter(engine, table: pa.Table, where: str) -> pa.Table:
    if where == 'true':
        return table
    from lum_app.risk.checks import _query
    return _query(engine, {'t': table}, f'SELECT * FROM t WHERE {where}')


def _apply_scope(engine, features: pa.Table, scope: str):
    """Production rows limited to rooftop (40Z) or land (tesisat no) plants; consumption kept."""
    if scope == 'all':
        return features, 'true'
    klass = 'çatı' if scope == 'roof' else 'arazi'
    kept = _filter(engine, features, f"kind <> 'production' OR facility_class = '{klass}'")
    monthly = (f"kind <> 'production' OR {'' if scope == 'roof' else 'NOT '}{EIC_PATTERN}")
    return (kept if kept.num_rows else None), monthly


def _settings_dict(settings) -> dict:
    try:
        return asdict(settings)
    except TypeError:
        return {name: getattr(settings, name) for name in settings.__slots__}


def _config(context: RiskContext, settings):
    """A config whose .risk is the run's settings (the dialog may override thresholds)."""
    if settings is context.config.risk:
        return context.config
    from copy import copy
    config = copy(context.config)
    config.risk = settings
    return config


def list_runs(cache_dir: Path) -> list[RiskRun]:
    root = Path(cache_dir) / 'risk'
    runs = []
    if root.is_dir():
        for path in root.glob('*/run.json'):
            try:
                run = RiskRun.from_dict(json.loads(path.read_text(encoding='utf-8')))
            except (OSError, ValueError, KeyError):
                continue
            if run.status == 'çalışıyor' and run.result_id not in _ACTIVE:
                run.status = 'yarım kaldı'
                run.message = run.message or 'Program çalışma bitmeden kapatıldı; bu sonuç eksik.'
            runs.append(run)
    return sorted(runs, key=lambda r: r.result_id, reverse=True)


def load_table(cache_dir: Path, result_id: str, name: str) -> pa.Table:
    if name not in OUTPUTS:
        raise ValueError(name)
    return pq.read_table(_folder(cache_dir, result_id) / f'{name}.parquet')


def rescore(cache_dir: Path, result_id: str, settings, engine) -> RiskRun:
    """v0.1.52: score a saved result again with new weights / levels — no feature rebuild.

    Findings stay as they were (thresholds are not re-applied); risk, VKN-group summary and the
    irregularity comparison are recomputed. The run records only the new weights and levels —
    its thresholds stay the ones its findings were made with.
    """
    run = next(r for r in list_runs(cache_dir) if r.result_id == result_id)
    not_run = [key for key in (run.skips or {}).get('ağırlığı_0', ()) if _weight_on(settings, key)]
    if not_run:
        raise ValueError(f"{', '.join(not_run)} bu sonuçta çalıştırılmadı (ağırlığı 0'dı). "
                         'Bu kontrolleri görmek için Çalıştır ile yeniden hesaplayın.')
    features = load_table(cache_dir, result_id, 'features')
    findings = load_table(cache_dir, result_id, 'findings')
    try:
        irregular = load_table(cache_dir, result_id, 'irregular')
    except (OSError, FileNotFoundError):                  # results from before v0.1.51
        irregular = None
    active = {k: set(v) for k, v in run.active.items()}
    risk = facility_risk(engine, findings, features, settings, active=active)
    run.comparison, comparison = irregularity_comparison(engine, risk, irregular, settings)
    folder = _folder(cache_dir, result_id)
    for name, table in (('risk', risk), ('groups', group_summary(engine, risk, settings)),
                        ('comparison', comparison)):
        pq.write_table(table, folder / f'{name}.parquet')
    new = _settings_dict(settings)
    run.settings = {**run.settings, 'weights': new['weights'], 'levels': new['levels']}
    _save(run, cache_dir)
    return run
