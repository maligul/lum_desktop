from scripts.diagnose_hourly_speed import error_category, fetch_one, sample_ids, summarize
from lum_app.config import AppConfig


def test_diagnostic_uses_hourly_post_shape_and_counts_pages_without_saving_rows() -> None:
    config = AppConfig()
    config.services.hourly_production_url = "production-service"
    config.services.hourly_consumption_url = "consumption-service"
    calls = []

    class Client:
        def iter_pages(self, url, payload, *, page_size, max_pages, method):
            calls.append((url, payload, page_size, max_pages, method))
            yield 1, [{"value": 1}, {"value": 2}], 2
            yield 2, [{"value": 3}], 2

    record = fetch_one(Client(), config, "consumption", 123, max_pages=3)
    assert calls == [("consumption-service", {"id": 123,
                     "page": {"number": 1, "size": config.etl.hourly_page_size}},
                     config.etl.hourly_page_size, 3, "POST")]
    assert record["status"] == "success"
    assert record["pages"] == 2
    assert record["rows"] == 3
    assert "value" not in record
    assert len(record["page_seconds"]) == 2


def test_diagnostic_sample_summary_and_safe_error_category() -> None:
    assert sample_ids([3, 1, 3, 2], 3, seed=17) == sample_ids([2, 3, 1], 3, seed=17)
    message = ('HTTP 400 (POST https://example.invalid?token=secret); '
               'servis yanıtı: {"errorCode":"(VAL)LUY-389"}')
    assert error_category(ValueError(message)) == "HTTP 400 (VAL)LUY-389"
    assert "secret" not in error_category(ValueError(message))
    summary = summarize([
        {"dataset": "production", "status": "success", "seconds": 2.0,
         "rows": 720, "pages": 1},
        {"dataset": "consumption", "status": "success", "seconds": 9.0,
         "rows": 720, "pages": 2},
        {"dataset": "consumption", "status": "error", "seconds": 180.0,
         "rows": 0, "pages": 0, "error_category": "Read timed out"},
    ], "consumption")
    assert summary["success_median_seconds"] == 9.0
    assert summary["multi_page_ids"] == 1
    assert summary["errors"] == {"Read timed out": 1}


def test_consumption_only_uses_one_monthly_snapshot(monkeypatch, tmp_path):
    from scripts import diagnose_hourly_speed as diag
    from lum_app.paths import RootLayout
    from types import SimpleNamespace
    config = AppConfig()
    config.services.hourly_consumption_url = 'https://example.invalid/consumption'
    config.auth.cas_url = 'https://example.invalid/cas'
    calls = []

    class Catalog:
        def __init__(self, layout): pass
        def latest(self, group, period):
            calls.append(('latest', group, period))
            return SimpleNamespace(run_id='monthly-42')
        def files(self, run, dataset):
            calls.append(('files', run.run_id, dataset))
            return [tmp_path / 'monthly.parquet']

    monkeypatch.setattr(diag, 'RunCatalog', Catalog, raising=False)
    monkeypatch.setattr(diag, 'distinct_values', lambda files, column: [11, 12, 13], raising=False)
    sampled, selected, totals = diag.resolve_sample(config, RootLayout(tmp_path), '2026-08', ('consumption',), 2, 17)
    assert sampled == 'monthly-42'
    assert len(selected['consumption']) == 2
    assert totals == {'consumption': 3}
    assert calls == [('latest', 'monthly_summary', '2026-08'), ('files', 'monthly-42', 'consumption')]


def test_preview_never_authenticates_or_writes(monkeypatch, tmp_path, capsys):
    import sys
    from scripts import diagnose_hourly_speed as diag
    from types import SimpleNamespace
    config = AppConfig()
    config.auth.cas_url = 'https://example.invalid/cas'
    config.services.hourly_consumption_url = 'https://example.invalid/consumption'
    config.paths.common_root_dir = str(tmp_path / 'data')
    monkeypatch.setattr(diag, 'load_config', lambda path: config)
    monkeypatch.setattr(diag, 'resolve_sample', lambda *a, **k: ('r-one', {'consumption':[123]}, {'consumption': 1}), raising=False)
    monkeypatch.setattr(diag.TgtProvider, 'get', lambda *a, **k: (_ for _ in ()).throw(AssertionError('auth called')))
    monkeypatch.setattr(diag.ApiClient, 'request_json', lambda *a, **k: (_ for _ in ()).throw(AssertionError('API called')))
    output = tmp_path / 'diagnostic.json'
    monkeypatch.setattr(sys, 'argv', ['diagnose_hourly_speed.py', '--config','unused', '--period','2026-08', '--dataset', 'consumption', '--output',str(output)])
    diag.main()
    assert not output.exists()
    assert not (tmp_path / 'data').exists()
    assert 'Önizleme' in capsys.readouterr().out


def test_fetch_one_attaches_real_page_context_for_each_request():
    from scripts import diagnose_hourly_speed as diag
    from contextlib import contextmanager
    config = AppConfig()
    config.services.hourly_consumption_url = 'consumption'
    contexts = []

    class Client:
        @contextmanager
        def diagnostic_context(self, **kwargs):
            contexts.append(kwargs)
            yield
        def iter_pages(self, url, payload, *, page_size, max_pages, method):
            for page in (1, 2):
                yield page, [{'value': 1}], 2

    result = diag.fetch_one(Client(), config, 'consumption', 456, max_pages=3)
    assert result['status'] == 'success'
    assert contexts[:2] == [
        {'dataset': 'consumption', 'source_id': '456', 'page': 1},
        {'dataset': 'consumption', 'source_id': '456', 'page': 2},
    ]


import json
import pytest


def test_worker_levels_validation():
    from scripts.diagnose_hourly_speed import parse_worker_levels
    assert parse_worker_levels(None, 4) == (4,)
    assert parse_worker_levels('4,8,12', 4) == (4, 8, 12)
    for invalid in ('', '4,4', '0', '21', '4,', 'a', '  ', '4, 0'):
        with pytest.raises(ValueError):
            parse_worker_levels(invalid, 4)


def test_round_wall_clock_includes_errors():
    from scripts.diagnose_hourly_speed import summarize_round
    rec = [
        {'dataset': 'consumption', 'status':'success','seconds':1.0,'rows':744,'pages':1},
        {'dataset': 'consumption', 'status':'success','seconds':2.0,'rows':744,'pages':1},
        {'dataset': 'consumption', 'status':'error','seconds':4.0,'rows':0,'pages':0,'error_category':'Read timed out'},
    ]
    summary = summarize_round(rec, dataset='consumption', workers=4, elapsed_seconds=10.0)
    assert summary['success_per_second'] == 0.2
    assert summary['completed_per_second'] == 0.3
    assert summary['rows_per_second'] == 148.8
    assert summary['p50_seconds'] == 1.5
    assert summary['p95_seconds'] >= summary['p90_seconds']
    assert summary['errors'] == {'Read timed out': 1}


def test_same_ids_every_round(monkeypatch):
    from scripts import diagnose_hourly_speed as diag
    config = AppConfig()
    config.services.hourly_consumption_url = 'consumption'
    calls = []

    def fake_fetch(client, cfg, dataset, source_id, *, max_pages):
        calls.append((dataset, source_id))
        return {'dataset':dataset, 'source_id':str(source_id), 'status':'success',
                'error_category':'', 'seconds':1., 'rows':744, 'pages':1}

    monkeypatch.setattr(diag, 'fetch_one', fake_fetch)
    for workers in (4, 8, 12):
        results, elapsed = diag.run_round(object(), config, [('consumption', i) for i in range(50)],
                                            workers=workers, max_pages=3)
        assert len(results) == 50 and elapsed >= 0
    for start in (0, 50, 100):
        assert set(calls[start:start+50]) == {('consumption', i) for i in range(50)}


def test_stop_on_error_and_keep_first_round(monkeypatch, tmp_path):
    from scripts import diagnose_hourly_speed as diag
    output = tmp_path / 'report.json'
    invoked = []

    def fake_round(client, config, tasks, *, workers, max_pages):
        invoked.append(workers)
        return ([{'dataset':'consumption','status':'error','source_id':'1',
                  'error_category':'Timeout','pages':0,'rows':0,'seconds':1.}], 10.)
    monkeypatch.setattr(diag, 'run_round', fake_round)
    report = {'schema_version': 2, 'rounds': [], 'stop_reason': None}
    diag.execute_rounds(None, AppConfig(), [('consumption',1)], (4,8,12), 3,
                        report, output)
    assert invoked == [4]
    recovered = json.loads(output.read_text(encoding='utf-8'))
    assert len(recovered['rounds']) == 1
    assert recovered['stop_reason'] == 'round_errors'
    assert recovered['rounds'][0]['summary'][0]['errors'] == {'Timeout':1}


def test_atomic_report_preserves_previous_on_write_error(monkeypatch, tmp_path):
    from scripts import diagnose_hourly_speed as diag
    import lum_app.atomic as atom
    target = tmp_path / 'existing.json'
    diag.write_report(target, {'rounds': [1]})
    before = target.read_bytes()
    def broken_dump(value, handle, **kw):
        handle.write('{"unfinished":')
        raise ValueError('interrupted')
    monkeypatch.setattr(atom.json, 'dump', broken_dump)
    with pytest.raises(ValueError):
        diag.write_report(target, {'rounds': [2]})
    assert target.read_bytes() == before


def test_zero_samples_fails_without_execution():
    from scripts import diagnose_hourly_speed as diag
    with pytest.raises(ValueError, match='boş'):
        diag.execute_rounds(None, AppConfig(), [], (4,8), 3, {'rounds': []}, None)


def test_cli_execute_writes_completed_mock_rounds_without_live_network(monkeypatch, tmp_path):
    import sys
    from scripts import diagnose_hourly_speed as diag
    import requests
    config = AppConfig()
    config.auth.cas_url = 'unused-private-cas'
    config.services.hourly_consumption_url = 'unused-private-service'
    config.paths.common_root_dir = str(tmp_path / 'untouched-data')
    monkeypatch.setattr(diag, 'load_config', lambda path: config)
    monkeypatch.setattr(diag, 'resolve_sample',
                        lambda *args, **kwargs: ('fixed-monthly-run', {'consumption':[11, 22]}, {'consumption':2}))
    monkeypatch.setattr(diag.getpass, 'getpass', lambda *args: 'hidden-password')
    monkeypatch.setenv(config.auth.username_env, 'hidden-username')
    monkeypatch.setattr(requests.Session, 'request',
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError('NETWORK FORBIDDEN')))

    class FakeClient:
        def __init__(self, http, tgt_provider, *, diagnostic_sink=None):
            self.diagnostic_lost_count = 0
        def iter_pages(self, url, payload, *, page_size, max_pages, method):
            assert method == 'POST' and url == 'unused-private-service'
            yield 1, [{'hour': 1}], 1

    monkeypatch.setattr(diag, 'ApiClient', FakeClient)
    target = tmp_path / 'measurement.json'
    monkeypatch.setattr(sys, 'argv', ['diag.py', '--config','unused','--period','2026-08',
                                     '--dataset','consumption','--per-dataset','2',
                                     '--worker-levels','4,8', '--execute', '--output', str(target)])
    diag.main()
    report = json.loads(target.read_text(encoding='utf-8'))
    assert report['schema_version'] == 2
    assert report['source_monthly_run_id'] == 'fixed-monthly-run'
    assert report['sample_ids_by_dataset'] == {'consumption':['11','22']}
    assert [item['workers'] for item in report['rounds']] == [4,8]
    assert all(item['summary'][0]['success'] == 2 for item in report['rounds'])
    assert report['stop_reason'] == 'all_rounds_completed'
    assert not (tmp_path / 'untouched-data').exists()
    assert 'hidden-password' not in target.read_text(encoding='utf-8')
    assert 'unused-private-service' not in target.read_text(encoding='utf-8')
