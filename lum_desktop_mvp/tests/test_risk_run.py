"""v0.1.49 T5: risk run orchestration."""
import threading

import pyarrow.parquet as pq
import pytest

from lum_app.errors import QueryCancelledError
from lum_app.risk.run import RiskContext, list_runs, load_table, run_risk
from lum_app.storage.catalog import RunCatalog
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


def test_risk_run_mirrors_first_and_reads_local(env, tmp_path):
    from lum_app.storage.mirror import LocalMirror
    mirror = LocalMirror(tmp_path / 'm', max_bytes=10**9)
    texts = []
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(),
                   progress=lambda text, done, total: texts.append(text), mirror=mirror)
    assert run.status == 'tamam'
    assert any('yerele alınıyor' in t for t in texts)
    usage = mirror.usage()
    assert usage['runs'] >= 2 and usage['bytes'] > 0          # hourly + monthly (+ approved) runs


def test_risk_cancel_during_copy(env, tmp_path, monkeypatch):
    from lum_app.storage.mirror import LocalMirror
    mirror = LocalMirror(tmp_path / 'm', max_bytes=10**9)
    cancel = QueryCancel()
    real = mirror.ensure

    def cancel_then_copy(*args, **kwargs):
        cancel.cancel()
        return real(*args, **kwargs)
    monkeypatch.setattr(mirror, 'ensure', cancel_then_copy)
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=cancel, stop_flag=threading.Event(), progress=lambda *a: None, mirror=mirror)
    assert run.status == 'iptal'


def test_scope_land_only(env, tmp_path):
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   mirror=None, scope='land')
    meters = {r['meter'] for r in load_table(tmp_path, run.result_id, 'risk').to_pylist()}
    assert meters == {'77'} and run.scope == 'land'


def test_scope_roof_only(env, tmp_path):
    run = run_risk(('production', 'consumption'), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   mirror=None, scope='roof')
    rows = load_table(tmp_path, run.result_id, 'risk').to_pylist()
    assert {r['meter'] for r in rows if r['kind'] == 'production'} == {A}
    assert any(r['kind'] == 'consumption' for r in rows)          # scope applies to production only


# ------------------------------------------------------------------ v0.1.51 T2

def test_mom_ratio_from_monthly(env, tmp_path):
    """mom_ratio = Ekran 1 total of the month / of the previous month (NULL when missing)."""
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    rows = {r['meter']: r for r in load_table(tmp_path, run.result_id, 'features').to_pylist()}
    assert rows[A]['mom_ratio'] == pytest.approx(131.0 / 40.0)
    assert rows['77']['mom_ratio'] is None


def test_lookback_months_built_but_not_scored(env, tmp_path):
    _add_october(env)
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    assert run.status == 'tamam' and run.history_periods == ('2026-10',)
    history = load_table(tmp_path, run.result_id, 'history')
    assert set(history.column('period').to_pylist()) == {'2026-10'}
    assert set(load_table(tmp_path, run.result_id, 'features').column('period').to_pylist()) == {'2026-11'}
    findings = load_table(tmp_path, run.result_id, 'findings')
    assert '2026-10' not in set(findings.column('period').to_pylist())
    assert list_runs(tmp_path)[0].history_periods == ('2026-10',)


def test_missing_lookback_listed(env, tmp_path):
    _add_october(env)
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    assert run.skips['geçmiş_ay_yok'] == ['2026-08', '2026-09']
    settings = env['config'].risk
    settings.weights['K5'] = 0                                  # K5 off → no lookback work
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    assert run.history_periods == () and 'geçmiş_ay_yok' not in run.skips


def test_run_records_k5_k6_stats(env, tmp_path):
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    assert run.status == 'tamam'
    for name in ('irregular', 'model_stats', 'comparison'):
        load_table(tmp_path, run.result_id, name)                  # written even when empty
    assert 'K5' in run.skips and 'K6' in run.skips
    assert run.skips['K6'].get('küçük_grup') == 2               # 2 meters < if_min_rows
    assert run.comparison == {}


# ------------------------------------------------------------------ v0.1.52 T1

def test_mirror_includes_irregularity(env, tmp_path):
    """22.12: Ekran 1 Usulsüzlük was read over SMB (572 s) — it is mirrored with the period now."""
    from lum_app.storage.mirror import LocalMirror
    _run(env['layout'], 'monthly_summary', 'irregularity',
         [{'meterReadingCompanyId': 10, 'taxNo': '1', 'groupNo': 1, 'irregularityType': 'Kaçak'}])
    mirror = LocalMirror(tmp_path / 'm', max_bytes=10**9)
    catalog = RunCatalog(env['layout'])
    run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
             cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None, mirror=mirror)
    runs = [r for r in catalog.list_runs(group='monthly_summary', period='2026-11')
            if 'irregularity' in r.datasets]
    assert runs and mirror.missing(catalog, runs, ['irregularity']) == []


# ------------------------------------------------------------------ v0.1.52 T3

def test_rescore_changes_risk_not_findings(env, tmp_path):
    from dataclasses import replace

    from lum_app.risk.run import rescore
    from lum_app.storage.query import QueryEngine
    settings = replace(env['config'].risk, jump_up_ratio=1.0, jump_floor_kwh=0)   # A: 40 → 131 kWh is K3
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   settings=settings)
    before = {r['meter']: r['risk'] for r in load_table(tmp_path, run.result_id, 'risk').to_pylist()}
    findings = load_table(tmp_path, run.result_id, 'findings').num_rows
    assert before[A] > 0 and findings > 0
    weights = {k: 0.0 for k in settings.weights}
    weights['K2'] = 1.0
    again = rescore(tmp_path, run.result_id, replace(settings, weights=weights), QueryEngine(threads=1))
    after = {r['meter']: r['risk'] for r in load_table(tmp_path, run.result_id, 'risk').to_pylist()}
    assert after[A] == 0 and load_table(tmp_path, run.result_id, 'findings').num_rows == findings
    assert again.settings['weights']['K1'] == 0.0
    assert list_runs(tmp_path)[0].settings['weights']['K1'] == 0.0
    assert again.active == run.active


def test_rescore_records_only_weights_and_levels(env, tmp_path):
    """Thresholds are not re-applied by rescore, so the run must keep the ones its findings used."""
    from dataclasses import replace

    from lum_app.risk.run import rescore
    from lum_app.storage.query import QueryEngine
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    changed = replace(env['config'].risk, peer_z=9.9, levels=[10, 20, 30],
                      weights={**env['config'].risk.weights, 'K2': 7.0})
    again = rescore(tmp_path, run.result_id, changed, QueryEngine(threads=1))
    assert again.settings['peer_z'] == run.settings['peer_z']
    assert again.settings['levels'] == [10, 20, 30] and again.settings['weights']['K2'] == 7.0


# ------------------------------------------------------------------ v0.1.52.post5

def test_abandoned_run_listed_as_unfinished(tmp_path):
    """23.12: a run whose program was closed stayed 'çalışıyor' in Önceki sonuçlar forever."""
    import json
    folder = tmp_path / 'risk' / '20261222-120000-abcdef'
    folder.mkdir(parents=True)
    (folder / 'run.json').write_text(json.dumps({
        'result_id': '20261222-120000-abcdef', 'kinds': ['production'], 'periods': ['2026-11'],
        'status': 'çalışıyor'}), encoding='utf-8')
    run = list_runs(tmp_path)[0]
    assert run.status == 'yarım kaldı' and 'kapatıldı' in run.message


def test_unexpected_error_recorded(env, tmp_path, monkeypatch):
    import lum_app.risk.run as run_module

    def broken(*args, **kwargs):
        raise RuntimeError('beklenmeyen')
    monkeypatch.setattr(run_module, 'run_checks', broken)
    with pytest.raises(RuntimeError):
        run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                 cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None)
    run = list_runs(tmp_path)[0]
    assert run.status == 'hata' and 'beklenmeyen' in run.message


# ------------------------------------------------------------------ v0.1.55: feature cache

def test_second_run_reuses_features(env, tmp_path, monkeypatch):
    """23.12: a re-run with the same data rebuilt every month (minutes); now it reads the saved features."""
    from dataclasses import replace

    import lum_app.risk.run as run_module
    calls = []
    real = run_module.build_period_features

    def counting(kind, period, **kwargs):
        calls.append((kind, period))
        return real(kind, period, **kwargs)
    monkeypatch.setattr(run_module, 'build_period_features', counting)

    def go(settings=None):
        return run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                        cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                        settings=settings)
    def november():
        return calls.count(('production', '2026-11'))
    first = go()
    assert november() == 1
    second = go(replace(env['config'].risk, weights={**env['config'].risk.weights, 'K2': 5.0}, peer_z=2.0))
    assert november() == 1                                          # weights/thresholds: features reused
    a = load_table(tmp_path, first.result_id, 'features').sort_by('meter')
    b = load_table(tmp_path, second.result_id, 'features').sort_by('meter')
    assert a.equals(b)
    go(replace(env['config'].risk, night_hours=[23, 0, 1]))          # a feature setting → rebuilt
    assert november() == 2


def test_new_fetch_invalidates_feature_cache(env, tmp_path, monkeypatch):
    import lum_app.risk.run as run_module
    from test_risk_features import _run, _ts, _common, A
    calls = []
    real = run_module.build_period_features
    monkeypatch.setattr(run_module, 'build_period_features',
                        lambda kind, period, **kw: calls.append(period) or real(kind, period, **kw))

    def go():
        run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path, cancel=QueryCancel(),
                 stop_flag=threading.Event(), progress=lambda *a: None)
    go()
    _run(env['layout'], 'hourly_detail', 'production',
         [{**_common(1, A, 'Güneş', 10.0), 'effectiveDate': _ts(1, 12), 'supply': 9.0, 'withdrawal': 0.0}])
    from lum_app.storage import catalog as catalog_module
    catalog_module.reset_manifest_cache()
    go()
    assert calls.count('2026-11') == 2


# ------------------------------------------------------------------ v0.1.55.post1

def test_zero_weight_checks_not_run(env, tmp_path, monkeypatch):
    """23.12: a check with weight 0 is not computed (it cannot change the score)."""
    from dataclasses import replace

    from lum_app.risk import checks as checks_module
    called = []
    for key in ('K2', 'K3'):
        name, function = checks_module.CHECKS[key]

        def counting(*args, _key=key, _function=function, **kwargs):
            called.append(_key)
            return _function(*args, **kwargs)
        monkeypatch.setitem(checks_module.CHECKS, key, (name, counting))
    settings = replace(env['config'].risk, weights={**env['config'].risk.weights, 'K2': 0.0, 'K3': 1.0})
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   settings=settings)
    assert run.status == 'tamam'
    assert called == ['K3']
    assert 'K2' in run.skips['ağırlığı_0'] and 'K3' not in run.skips['ağırlığı_0']
    assert 'K2' not in set(load_table(tmp_path, run.result_id, 'findings').column('check').to_pylist())


def test_rescore_refuses_check_that_did_not_run(env, tmp_path):
    from dataclasses import replace

    from lum_app.risk.run import rescore
    from lum_app.storage.query import QueryEngine
    settings = replace(env['config'].risk, weights={**env['config'].risk.weights, 'K3': 0.0})
    run = run_risk(('production',), ('2026-11',), context=_context(env), cache_dir=tmp_path,
                   cancel=QueryCancel(), stop_flag=threading.Event(), progress=lambda *a: None,
                   settings=settings)
    raised = replace(settings, weights={**settings.weights, 'K3': 2.0})
    with pytest.raises(ValueError, match='K3'):
        rescore(tmp_path, run.result_id, raised, QueryEngine(threads=1))
    rescore(tmp_path, run.result_id, replace(settings, weights={**settings.weights, 'K2': 9.0}),
            QueryEngine(threads=1))                                   # a check that ran: fine
