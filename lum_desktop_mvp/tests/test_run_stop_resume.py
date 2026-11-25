from pathlib import Path
import pytest
pytest.importorskip('pyarrow')
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog


def test_stop_with_committed_data_returns_stopped_partial_and_preserves_files(tmp_path):
    layout = RootLayout(tmp_path)
    store = RunStore(layout,'monthly_summary','2026-09',parameters={'pipeline':'monthly_summary'})
    store.commit_batch({'production':[{'x':1}]},[{'dataset':'production','source_id':'1','status':'success','row_count':1}])
    files = list(store.manifest['datasets']['production']['files'])
    final = store.finish(stop_requested_at='2026-11-02T09:00:00+00:00')
    assert final['status'] == 'stopped_partial'
    assert final['stopped_at'] and final['stop_requested_at']
    assert all((layout.root / f).is_file() for f in files)
    assert RunCatalog(layout).list_runs(group='monthly_summary')[0].status == 'stopped_partial'
    with pytest.raises(Exception):
        RunCatalog(layout).latest('monthly_summary','2026-09')


def test_stop_without_data_returns_stopped_empty(tmp_path):
    store = RunStore(RootLayout(tmp_path),'monthly_summary','2026-09')
    store.commit_batch({'tax_groups':[{'group':1}]},[{'dataset':'tax_groups','source_id':'__period__','status':'success','row_count':1}])
    assert store.finish(stop_requested_at='2026-11-02T09:00:00+00:00')['status'] == 'stopped_empty'


def test_resume_keeps_run_id_and_reenters_running(tmp_path):
    layout = RootLayout(tmp_path)
    params={'pipeline':'monthly_summary'}
    store=RunStore(layout,'monthly_summary','2026-09',parameters=params)
    initial_started=store.manifest['started_at']
    store.finish(stop_requested_at='2026-11-02T09:00:00+00:00')
    resumed=RunStore(layout,'monthly_summary','2026-09',parameters=params,run_id=store.run_id)
    resumed.begin_resume(expected_group='monthly_summary',expected_period='2026-09',expected_parameters=params)
    assert resumed.manifest['status']=='running'
    assert resumed.manifest['started_at']==initial_started
    assert resumed.manifest['run_id']==store.run_id
    assert resumed.manifest['events'][-1]['event']=='resume'


def test_resume_rejects_changed_period_group_or_dataset_without_mutation(tmp_path):
    layout=RootLayout(tmp_path)
    store=RunStore(layout,'monthly_summary','2026-09',parameters={'pipeline':'monthly_summary'})
    store.finish(stop_requested_at='2026-11-02T09:00:00+00:00')
    before=store.manifest_path.read_bytes()
    with pytest.raises(ValueError):
        RunStore(layout,'monthly_summary','2026-08',parameters={'pipeline':'monthly_summary'},run_id=store.run_id)
    with pytest.raises(ValueError):
        RunStore(layout,'monthly_summary','2026-09',parameters={'pipeline':'other'},run_id=store.run_id)
    assert store.manifest_path.read_bytes()==before
