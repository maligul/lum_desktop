"""Derived normalized snapshots must never mix generations after raw resume."""
import pytest
pytest.importorskip('pyarrow')
from lum_app.etl.run_store import RunStore
from lum_app.etl.writer import write_parquet_atomic, parquet_columns
from lum_app.etl.resume_state import source_fingerprint
from lum_app.paths import RootLayout


def _publish(store, generation, value):
    path=store.run_dir / 'approved_meter_normalized' / f'generation={generation}' / 'part-0000.parquet'
    rows=[{'meterId':1,'withdrawal':value}]
    count=write_parquet_atomic(path, rows, metadata={
        "_lum_run_id": store.run_id,
        "_lum_extracted_at": store.extracted_at,
        "_lum_period": store.period,
        "_lum_dataset": "approved_meter_normalized",
    })
    store.publish_derived_generation('approved_meter_normalized',generation,[{
        'files':[{'path':store._relative(path),'rows':count,'columns':parquet_columns(path)}],
        'outcomes':[{'dataset':'approved_meter_normalized','source_id':'partition=0000/0001',
                     'row_count':count,'status':'success'}],
    }],source_fingerprint=source_fingerprint(store.manifest['datasets']['approved_meter']['files']))
    return path


def test_resumed_raw_additions_rebuild_normalized_generation_without_duplicates(tmp_path):
    store=RunStore(RootLayout(tmp_path),'approved_meter','2026-09')
    store.commit_batch({'approved_meter':[{'meterId':1,'withdrawal':30}]},
                       [{'dataset':'approved_meter','source_id':'mrc=1|meter=1','status':'success','row_count':1}])
    old_file=_publish(store,'old',30)
    assert store.manifest['datasets']['approved_meter_normalized']['rows']==1
    store.commit_batch({'approved_meter':[{'meterId':2,'withdrawal':20}]},
                       [{'dataset':'approved_meter','source_id':'mrc=1|meter=2','status':'success','row_count':1}])
    assert 'approved_meter_normalized' not in store.manifest['datasets']
    new_file=_publish(store,'new',50)
    assert store.manifest['datasets']['approved_meter_normalized']['files']==[store._relative(new_file)]
    assert old_file.exists()
    store.refresh_manifest()
    assert store.manifest['datasets']['approved_meter_normalized']['rows']==1


def test_crash_before_derived_generation_flip_keeps_previous_generation_visible(tmp_path):
    layout=RootLayout(tmp_path)
    store=RunStore(layout,'approved_meter','2026-09')
    store.commit_batch({'approved_meter':[{'meterId':1,'withdrawal':30}]},[])
    _publish(store,'old',30)
    ghost=store.run_dir / '_batches' / 'derived-ghost.json'
    from lum_app.atomic import atomic_write_json
    atomic_write_json(ghost, {'batch_name':'derived-ghost','derived_generation':'ghost',
                              'committed_at':'2099-01-01T00:00:00+00:00',
                              'files':{'approved_meter_normalized':[]},'outcomes':[]})
    store.refresh_manifest()
    assert store.manifest['derived_generations']['approved_meter_normalized']['generation']=='old'
    assert store.manifest['datasets']['approved_meter_normalized']['rows']==1
