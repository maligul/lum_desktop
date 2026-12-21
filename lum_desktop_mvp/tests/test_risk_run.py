"""v0.1.49 T5: risk run orchestration."""
import threading

import pyarrow.parquet as pq
import pytest

from lum_app.errors import QueryCancelledError
from lum_app.risk.run import RiskContext, list_runs, load_table, run_risk
from lum_app.storage.query import QueryCancel
from test_risk_features import A, _common, _run, _ts, env  # noqa: F401  (fixture)


def _context(env):
    return RiskContext(**env)


def _add_october(env):
    layout = env['layout']
    rows = []
    for hour in range(24):
        rows.append({**_common(1, A, 'Güneş', 10.0), 'effectiveDate': f'2026-10-01T{hour:02d}:00:00+03:00',
                     'supply': 5.0 if 6 <= hour <= 18 else 0.0})
    _run(layout, 'hourly_detail', 'production', rows, period='2026-10')


def test_run_writes_all_outputs(env, tmp_path):
    env['config'].risk.night_min_hours = 1                      # one night hour flags K1 here
    progress = []
    run = run_risk(('production', 'consumption'), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(),
                   progress=lambda text, done, total: progress.append((text, done, total)))
    assert run.status == 'tamam' and run.done_periods == ('2026-11',)
    folder = tmp_path / 'risk' / run.result_id
    for name in ('features', 'findings', 'risk', 'groups', 'companies', 'night_points'):
        assert (folder / f'{name}.parquet').exists(), name
    risk = {r['meter']: r for r in load_table(tmp_path, run.result_id, 'risk').to_pylist()}
    assert 'K1' in risk[A]['triggered_checks']
    points = load_table(tmp_path, run.result_id, 'night_points').to_pylist()
    assert [(p['meter'], p['kwh']) for p in points] == [(A, 1.0)]
    assert progress[-1][1] == progress[-1][2]
    assert [r.result_id for r in list_runs(tmp_path)] == [run.result_id]


def test_safe_stop_keeps_done_periods(env, tmp_path):
    """[RF-4]"""
    _add_october(env)
    stop = threading.Event()

    def progress(text, done, total):
        if done >= 1:
            stop.set()
    run = run_risk(('production',), ('2026-10', '2026-11'), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=stop, progress=progress)
    assert run.status == 'kısmi' and run.done_periods == ('2026-10',)
    features = load_table(tmp_path, run.result_id, 'features')
    assert set(features.column('period').to_pylist()) == {'2026-10'}
    assert list_runs(tmp_path)[0].status == 'kısmi'


def test_cancel_marks_run_cancelled(env, tmp_path):
    cancel = QueryCancel()
    cancel.cancel()
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=cancel, stop_flag=threading.Event(), progress=lambda *a: None)
    assert run.status == 'iptal'
    assert list_runs(tmp_path)[0].status == 'iptal'
