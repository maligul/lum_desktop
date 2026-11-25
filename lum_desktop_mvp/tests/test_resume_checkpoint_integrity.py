import pytest
pytest.importorskip('pyarrow')
from lum_app.etl.run_store import RunStore
from lum_app.atomic import atomic_write_json
from lum_app.paths import RootLayout


def test_crash_before_batch_manifest_retries_id(tmp_path):
    layout=RootLayout(tmp_path)
    store=RunStore(layout,'monthly_summary','2026-09')
    (store.run_dir / 'production' / 'part.parquet').parent.mkdir(parents=True)
    (store.run_dir / 'production' / 'part.parquet').write_bytes(b'PAR1')
    store.finish(fatal_error='crash')
    resumed=RunStore(layout,'monthly_summary','2026-09',run_id=store.run_id)
    assert ('production','10') not in resumed.completed_keys()


def test_missing_published_file_invalidates_completed_checkpoint(tmp_path):
    layout=RootLayout(tmp_path)
    store=RunStore(layout,'monthly_summary','2026-09')
    store.commit_batch({'production':[{'id':10}]},[{'dataset':'production','source_id':'10','status':'success','row_count':1}])
    file=layout.root / store.manifest['datasets']['production']['files'][0]
    file.unlink()
    store.finish(fatal_error='crash')
    resumed=RunStore(layout,'monthly_summary','2026-09',run_id=store.run_id)
    assert ('production','10') not in resumed.completed_keys()
    assert resumed.manifest.get('datasets',{}).get('production',{}).get('rows',0)==0
