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

    @classmethod
    def from_dict(cls, raw: dict) -> 'RiskRun':
        return cls(raw['result_id'], tuple(raw['kinds']), tuple(raw['periods']),
                   tuple(raw.get('done_periods', ())), raw.get('status', ''), raw.get('settings', {}),
                   raw.get('started_at', ''), raw.get('finished_at', ''), raw.get('skips', {}),
                   raw.get('message', ''))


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


def run_risk(kinds, periods, *, context: RiskContext, cache_dir: Path, cancel: QueryCancel,
             stop_flag: threading.Event, progress: Callable[[str, int, int], None],
             settings=None) -> RiskRun:
    settings = settings or context.config.risk
    periods = tuple(sorted(periods))
    now = datetime.now()
    run = RiskRun(f'{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}', tuple(kinds), periods,
                  settings=_settings_dict(settings), started_at=now.isoformat(timespec='seconds'))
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
            progress(f'{period}: değişkenler hesaplanıyor', index, total)
            for kind in run.kinds:
                table = build_period_features(kind, period, cancel=cancel, **common)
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
        progress('Kontroller çalışıyor', len(run.done_periods), total)
        lookback = sorted({_shift(p, -k) for p in run.done_periods for k in range(0, 13)})
        monthly = _concat([monthly_totals(kind, lookback, cancel=cancel, **common) for kind in run.kinds])
        if monthly is None:
            monthly = monthly_totals(run.kinds[0], (), **common)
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
        run.skips = skips
        run.status = 'tamam' if run.done_periods == periods else 'kısmi'
    except QueryCancelledError:
        run.status, run.message = 'iptal', 'Kullanıcı iptal etti.'
    run.finished_at = datetime.now().isoformat(timespec='seconds')
    _save(run, cache_dir)
    progress('Bitti' if run.status != 'iptal' else 'İptal edildi', total, total)
    return run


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
