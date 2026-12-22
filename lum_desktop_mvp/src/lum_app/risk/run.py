"""Risk run orchestration (v0.1.49): features period by period, then checks and scoring.

Results go to ``<local_cache>/risk/<result_id>/``: features, findings, risk, groups,
companies, night_points (.parquet) and run.json. İptal stops at once (status
'iptal'); Güvenli durdur finishes the current period and keeps what is done
(status 'kısmi').
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
import threading
from pathlib import Path
from typing import Any, Callable, Mapping
import uuid

import pyarrow as pa
import pyarrow.parquet as pq

from lum_app.atomic import atomic_write_json
from lum_app.errors import QueryCancelledError
from lum_app.risk.checks import run_checks
from lum_app.risk.features import build_period_features, monthly_totals, night_points
from lum_app.risk.features_approved import build_period_features_approved
from lum_app.risk.scoring import company_findings, facility_risk, group_summary
from lum_app.storage.query import QueryCancel

OUTPUTS = ('features', 'findings', 'risk', 'groups', 'companies', 'night_points')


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

    @classmethod
    def from_dict(cls, raw: dict) -> 'RiskRun':
        return cls(raw['result_id'], tuple(raw['kinds']), tuple(raw['periods']),
                   tuple(raw.get('done_periods', ())), raw.get('status', ''), raw.get('settings', {}),
                   raw.get('started_at', ''), raw.get('finished_at', ''), raw.get('skips', {}),
                   raw.get('message', ''), raw.get('scope', 'all'), raw.get('source', 'lum'))


def _folder(cache_dir: Path, result_id: str) -> Path:
    return Path(cache_dir) / 'risk' / result_id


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


MIRROR_TABLES = (('hourly_detail', None), ('monthly_summary', None), ('approved_meter', 'approved_meter'))
APPROVED_MIRROR_TABLES = (('approved_meter_hourly_other', 'meter_hourly'), ('approved_meter_hourly', 'meter_hourly'),
                          ('monthly_summary', None),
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
    folder = _folder(cache_dir, run.result_id)
    common = dict(run_catalog=context.run_catalog, engine=context.engine, config=_config(context, settings),
                  snapshot=context.snapshot, common_fields=context.common_fields, layout=context.layout)
    total = len(periods) + 1
    feature_tables: list[pa.Table] = []
    try:
        for index, period in enumerate(periods):
            if stop_flag.is_set():
                break
            mirror_period(mirror, context, period, run.kinds, cancel,
                          lambda done, size, _t, p=period, i=index: progress(
                              f'{p}: yerele alınıyor {done / 1e6:.0f}/{size / 1e6:.0f} MB', i, total),
                          tables=tables)
            progress(f'{period}: değişkenler hesaplanıyor', index, total)
            for kind in run.kinds:
                table = builder(kind, period, cancel=cancel, **common)
                if source == 'approved':
                    unmatched[kind] = unmatched.get(kind, 0) + int(
                        (table.schema.metadata or {}).get(b'lum_unmatched', b'0'))
                if table.num_rows:
                    feature_tables.append(table)
            run.done_periods = run.done_periods + (period,)
            progress(f'{period}: tamam', index + 1, total)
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
        progress('Kontroller çalışıyor', len(run.done_periods), total)
        lookback = sorted({_shift(p, -k) for p in run.done_periods for k in range(0, 13)})
        monthly = _concat([monthly_totals(kind, lookback, cancel=cancel, **common) for kind in run.kinds])
        if monthly is None:
            monthly = monthly_totals(run.kinds[0], (), **common)
        monthly = _filter(context.engine, monthly, monthly_filter)
        findings, skips = run_checks(context.engine, features, monthly, settings)
        risk = facility_risk(context.engine, findings, features, settings)
        groups = group_summary(context.engine, risk, settings)
        companies = company_findings(context.engine, findings)
        night_meters = {}
        for row in findings.select(['kind', 'meter', 'period', 'check']).to_pylist():
            if row['check'] == 'K1':
                night_meters.setdefault(row['period'], set()).add(row['meter'])
        points = _concat([night_points(p, m, cancel=cancel, **common) for p, m in night_meters.items()]) \
            or night_points(periods[0], (), **common)
        for name, table in (('features', features), ('findings', findings), ('risk', risk),
                            ('groups', groups), ('companies', companies), ('night_points', points)):
            pq.write_table(table, folder / f'{name}.parquet')
        if source == 'approved':
            skips['onaylı_lümde_yok'] = unmatched
        run.skips = skips
        run.status = 'tamam' if run.done_periods == periods else 'kısmi'
    except QueryCancelledError:
        run.status, run.message = 'iptal', 'Kullanıcı iptal etti.'
    run.finished_at = datetime.now().isoformat(timespec='seconds')
    _save(run, cache_dir)
    progress('Bitti' if run.status != 'iptal' else 'İptal edildi', total, total)
    return run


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
                runs.append(RiskRun.from_dict(json.loads(path.read_text(encoding='utf-8'))))
            except (OSError, ValueError, KeyError):
                continue
    return sorted(runs, key=lambda r: r.result_id, reverse=True)


def load_table(cache_dir: Path, result_id: str, name: str) -> pa.Table:
    if name not in OUTPUTS:
        raise ValueError(name)
    return pq.read_table(_folder(cache_dir, result_id) / f'{name}.parquet')
