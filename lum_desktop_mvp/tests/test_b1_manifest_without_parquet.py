"""Exercise real RunStore state transitions with a no-Parquet stub in a subprocess.

This is *not* a substitute for the Windows/Parquet integration tests. It keeps
checkpoint identity and manifest semantics testable in minimal CI images.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


RUNNER = r'''
import json, sys, types, tempfile
from pathlib import Path
writer = types.ModuleType('lum_app.etl.writer')
def write_parquet_atomic(path, rows, *, metadata=None):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(json.dumps(rows).encode('utf-8'))
    return len(rows)
def parquet_columns(path):
    return [{'name':'meterId','data_type':'BIGINT'}]
def copy_file_atomic(src,dst):
    from shutil import copyfile
    Path(dst).parent.mkdir(parents=True,exist_ok=True)
    copyfile(src,dst)
writer.write_parquet_atomic=write_parquet_atomic
writer.parquet_columns=parquet_columns
writer.copy_file_atomic=copy_file_atomic
sys.modules['lum_app.etl.writer']=writer
from lum_app.paths import RootLayout
from lum_app.etl.run_store import RunStore
from lum_app.etl.resume_state import source_fingerprint
root=RootLayout(Path(sys.argv[1]))
parameters={'pipeline':'approved_meter','request_source':'monthly_summary','summary_run_id':'r-up','isLastVersion':True,'version':None}
store=RunStore(root,'approved_meter','2026-09',parameters=parameters)
store.commit_batch({'approved_meter':[{'meterId':1,'withdrawal':30}]},
                   [{'dataset':'approved_meter','source_id':'1','status':'success','row_count':1}])
raw_file = root.root / store.manifest['datasets']['approved_meter']['files'][0]
assert raw_file.is_file()
old_path=store.run_dir / 'approved_meter_normalized' / 'generation=old' / 'part.parquet'
write_parquet_atomic(old_path,[{'meterId':1,'withdrawal':30}])
store.publish_derived_generation('approved_meter_normalized','old',[{
    'files':[{'path':store._relative(old_path),'rows':1,'columns':parquet_columns(old_path)}],
    'outcomes':[{'dataset':'approved_meter_normalized','source_id':'partition=0',
                 'status':'success','row_count':1}],
}], source_fingerprint=source_fingerprint(store.manifest['datasets']['approved_meter']['files']))
assert store.manifest['datasets']['approved_meter_normalized']['rows']==1
assert store.finish(stop_requested_at='2026-11-02T00:00:00+00:00')['status']=='stopped_partial'
original_id=store.run_id
resumed=RunStore(root,'approved_meter','2026-09',parameters=parameters,run_id=original_id)
assert ('approved_meter','1') in resumed.completed_keys()
resumed.begin_resume(expected_group='approved_meter',expected_period='2026-09',expected_parameters=parameters)
assert resumed.manifest['status']=='running'
resumed.commit_batch({'approved_meter':[{'meterId':2,'withdrawal':20}]},
                     [{'dataset':'approved_meter','source_id':'2','status':'success','row_count':1}])
assert 'approved_meter_normalized' not in resumed.manifest['datasets']
new_path=resumed.run_dir / 'approved_meter_normalized' / 'generation=new' / 'part.parquet'
write_parquet_atomic(new_path,[{'meterId':1,'withdrawal':50}])
resumed.publish_derived_generation('approved_meter_normalized','new',[{
    'files':[{'path':resumed._relative(new_path),'rows':1,'columns':parquet_columns(new_path)}],
    'outcomes':[{'dataset':'approved_meter_normalized','source_id':'partition=0',
                 'status':'success','row_count':1}],
}], source_fingerprint=source_fingerprint(resumed.manifest['datasets']['approved_meter']['files']))
assert resumed.manifest['datasets']['approved_meter_normalized']['files']==[resumed._relative(new_path)]
assert resumed.finish()['status']=='success'
assert resumed.manifest['datasets']['approved_meter']['rows']==2
# A missing partition loses its completion marker instead of skipping the source.
raw_file.unlink()
recovered=RunStore(root,'approved_meter','2026-09',parameters=parameters,run_id=original_id)
assert ('approved_meter','1') not in recovered.completed_keys()
assert ('approved_meter','2') in recovered.completed_keys()
assert 'approved_meter_normalized' not in recovered.manifest['datasets']
# New datasets cannot be published on a stopped run.
try:
    recovered.publish_derived_generation('approved_meter_normalized','g',[],source_fingerprint='bad')
except ValueError: pass
else: raise AssertionError('publish bypassed validation')
'''


def test_real_store_state_machine_and_lost_batch_verification(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(project_root / 'src'))
    result = subprocess.run([sys.executable, '-c', RUNNER, str(tmp_path)],
                            text=True, capture_output=True, env=env, timeout=20)
    assert result.returncode == 0, result.stdout + '\n' + result.stderr


UPSTREAM_RUNNER = RUNNER.split("root=RootLayout(Path(sys.argv[1]))")[0] + r'''
query=types.ModuleType('lum_app.storage.query')
query.QueryEngine=type('QueryEngine',(),{})
query.ColumnInfo=type('ColumnInfo',(),{})
query.quote_identifier=lambda value:'"'+str(value)+'"'
sys.modules['lum_app.storage.query']=query
from lum_app.config import AppConfig
from lum_app.etl.approved_meter import ApprovedMeterPipeline
root=RootLayout(Path(sys.argv[1]))
c=AppConfig()
c.auth.cas_url='fake-cas';c.services.approved_meter_url='fake-service'
parameters={'pipeline':'approved_meter','request_source':'monthly_summary',
            'summary_run_id':'r-deleted-upstream','isLastVersion':True,'version':None}
store=RunStore(root,'approved_meter','2026-09',parameters=parameters)
store.finish(stop_requested_at='2026-11-02T00:00:00+00:00')
before=store.manifest_path.read_bytes()
try:
    ApprovedMeterPipeline(c,root,object()).run('2026-09',resume_run_id=store.run_id)
except Exception: pass
else: raise AssertionError('Missing upstream source not rejected')
assert store.manifest_path.read_bytes()==before, 'Rejected resume mutated the source manifest'
'''


def test_deleted_pinned_approved_meter_upstream_rejects_without_manifest_mutation(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(project_root / 'src'))
    result = subprocess.run([sys.executable, '-c', UPSTREAM_RUNNER, str(tmp_path)],
                            text=True, capture_output=True, env=env, timeout=20)
    assert result.returncode == 0, result.stdout + '\n' + result.stderr
