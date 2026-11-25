"""E0 CLI security and offline integration (real parquet cases require pyarrow)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lum_app.config import AppConfig, PathsConfig
from lum_app.errors import ConfigurationError
from lum_app.storage.merge_diagnostics import run_merge_diagnostic
from scripts.diagnose_merge import main


def _config(tmp_path):
    shared = tmp_path / 'shared'
    local = tmp_path / 'local'
    return AppConfig(paths=PathsConfig(str(shared),str(local)))


def _snapshot(config, *, summary_period='2026-08', meter_period='2026-08',
              summary_status='success', meter_status='success', actual_parquet=False):
    layout = config.common_root
    manifest_dir = layout / 'manifests' / 'runs'
    manifest_dir.mkdir(parents=True, exist_ok=True)
    file_hashes={}
    for group, run_id, period, dataset, rows, status in (
        ('monthly_summary','r-s',summary_period,'consumption',[
            {'meterId':'201','_lum_source_id':'a','_lum_period':summary_period},
            {'meterId':'202','_lum_source_id':'b','_lum_period':summary_period},
            {'meterId':'0201','_lum_source_id':'c','_lum_period':summary_period}],summary_status),
        ('approved_meter','r-m',meter_period,'approved_meter_normalized',[
            {'meterId':'201','_lum_source_id':'a','_lum_period':meter_period},
            {'meterId':'203','_lum_source_id':'b','_lum_period':meter_period}],meter_status),
    ):
        file = layout / 'data' / group / f'period={period}' / f'run_id={run_id}' / dataset / 'part.parquet'
        file.parent.mkdir(parents=True, exist_ok=True)
        if actual_parquet:
            from lum_app.etl.writer import write_parquet_atomic
            write_parquet_atomic(file, rows, metadata={})
        else:
            file.write_bytes(b'PARQUET-MOCK')
        manifest = manifest_dir / f'{run_id}.json'
        manifest.write_text(json.dumps({
            'run_id':run_id, 'group':group, 'period':period, 'status':status,
            'started_at':'2026-10-01T00:00:00+00:00',
            'datasets':{dataset:{'files':[file.relative_to(layout).as_posix()],
                                 'schema_complete':True,
                                 'columns':[{'name':name,'data_type':'VARCHAR'} for name in rows[0]]}},
        }),encoding='utf-8')
        for p in (file,manifest):
            file_hashes[p] = hashlib.sha256(p.read_bytes()).hexdigest()
    return file_hashes


def _run(config, **overrides):
    kwargs={'period':'2026-08','dataset':'consumption','summary_run_id':'r-s',
            'meter_run_id':'r-m'}
    kwargs.update(overrides)
    return run_merge_diagnostic(config, **kwargs)


def test_cli_malformed_period_or_bad_sample_count_exits_cleanly(tmp_path,capsys):
    config_path = tmp_path/'config.toml'
    config_path.write_text(f'[paths]\ncommon_root_dir={json.dumps(str(tmp_path/"shared"))}\n'
                           f'local_cache_dir={json.dumps(str(tmp_path/"local"))}\n',encoding='utf-8')
    for args in [('--period','2026-99'),('--sample-size','200')]:
        cli_args=['--config',str(config_path),'--period','2026-08','--dataset','consumption',
                  '--summary-run-id','r-s','--meter-run-id','r-m',*args]
        assert main(cli_args) != 0
    assert 'Hata' in capsys.readouterr().err


def test_cli_rejects_output_inside_common_root(tmp_path):
    config=_config(tmp_path)
    _snapshot(config)
    with pytest.raises(ConfigurationError, match='ortak'):
        _run(config,output_root=config.common_root/'exports')


def test_cli_rejects_cross_period_runs(tmp_path):
    config=_config(tmp_path)
    _snapshot(config,meter_period='2026-09')
    with pytest.raises(ConfigurationError, match='dönemi'):
        _run(config)


def test_cli_does_not_create_shared_root(tmp_path):
    config=_config(tmp_path)
    with pytest.raises(Exception):
        _run(config)
    assert not config.common_root.exists()


def test_cli_handles_missing_dataset_without_report(tmp_path):
    config=_config(tmp_path)
    _snapshot(config)
    from lum_app.errors import DatasetNotFoundError
    with pytest.raises(DatasetNotFoundError):
        _run(config,dataset='irregularity')
    assert not config.local_cache.exists()


def test_cli_never_calls_epys(tmp_path,monkeypatch):
    import requests
    monkeypatch.setattr(requests.Session,'request',lambda *a,**k: (_ for _ in ()).throw(AssertionError('network access')))
    config=_config(tmp_path)
    _snapshot(config)
    with pytest.raises(ConfigurationError,match='ortak'):
        _run(config,output_root=config.common_root)


def test_cli_runs_only_on_saved_parquets(tmp_path):
    pytest.importorskip('pyarrow')
    config=_config(tmp_path)
    before=_snapshot(config,actual_parquet=True)
    paths=_run(config)
    import duckdb
    assert paths['summary'].exists()
    result=json.loads(paths['summary'].read_text(encoding='utf-8'))
    assert result['baseline']['summary_rows']==3
    assert result['baseline']['matched_summary_rows']==1
    assert result['baseline']['unmatched_summary_rows']==2
    assert result['detail_rows']==2
    assert duckdb.sql(f"SELECT COUNT(*) FROM read_parquet('{paths['details']}')").fetchone()[0]==2
    assert {f:hashlib.sha256(f.read_bytes()).hexdigest() for f in before}==before


def test_cli_reports_partial_run_warning(tmp_path):
    pytest.importorskip('pyarrow')
    config=_config(tmp_path)
    _snapshot(config,actual_parquet=True,meter_status='partial')
    report=_run(config)
    assert 'meter_run_partial' in json.loads(report['summary'].read_text(encoding='utf-8'))['warnings']


def test_cli_does_not_modify_source_or_manifest_hashes(tmp_path):
    pytest.importorskip('pyarrow')
    config=_config(tmp_path)
    before=_snapshot(config,actual_parquet=True)
    _run(config)
    assert {f:hashlib.sha256(f.read_bytes()).hexdigest() for f in before}==before


@pytest.mark.skipif(
    __import__('os').environ.get('LUM_E0_LARGE_TEST') != '1',
    reason='120k+ Parquet smoke runs only with LUM_E0_LARGE_TEST=1 on a DuckDB+PyArrow host',
)
def test_large_multifile_parquet_integration_preserves_all_unmatched(tmp_path):
    """Optional Windows smoke: 120001 source rows, multi-part, no source modification."""
    pa = pytest.importorskip('pyarrow')
    pq = pytest.importorskip('pyarrow.parquet')
    config = _config(tmp_path)
    root = config.common_root
    manifests = root / 'manifests' / 'runs'
    manifests.mkdir(parents=True, exist_ok=True)
    before = {}
    for group, run_id, dataset in (
        ('monthly_summary', 'r-large-summary', 'consumption'),
        ('approved_meter', 'r-large-meter', 'approved_meter_normalized'),
    ):
        files = []
        batches = (range(0,40000), range(40000,80000), range(80000,120001)) if group == 'monthly_summary' else (range(1000),)
        for batch, values in enumerate(batches):
            path = root / 'data' / group / 'period=2026-08' / f'run_id={run_id}' / dataset / f'part-{batch}.parquet'
            path.parent.mkdir(parents=True, exist_ok=True)
            rows = [{'meterId': f'k{x}', '_lum_period':'2026-08', '_lum_source_id':f's{x}'} for x in values]
            pq.write_table(pa.Table.from_pylist(rows), path, compression='zstd')
            files.append(path.relative_to(root).as_posix())
            before[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest = manifests / f'{run_id}.json'
        manifest.write_text(json.dumps({
            'run_id':run_id, 'group':group, 'period':'2026-08', 'status':'success',
            'datasets': {dataset:{'files':files, 'schema_complete':True,
                                  'columns':[{'name':x,'data_type':'VARCHAR'}
                                             for x in ('meterId','_lum_period','_lum_source_id')]}},
        }), encoding='utf-8')
        before[manifest] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    result = run_merge_diagnostic(config, period='2026-08', dataset='consumption',
                                  summary_run_id='r-large-summary',meter_run_id='r-large-meter')
    summary = json.loads(result['summary'].read_text(encoding='utf-8'))
    assert summary['baseline']['summary_rows'] == 120001
    assert summary['baseline']['matched_summary_rows'] == 1000
    assert summary['baseline']['unmatched_summary_rows'] == 119001
    assert summary['detail_rows'] == 119001
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == value for path,value in before.items())
