"""Real monthly scheduler/checkpoint logic with fake Parquet bytes (not integration)."""
from __future__ import annotations
import os
import subprocess
import sys
from pathlib import Path

RUNNER = r'''
import json,sys,types
from pathlib import Path
writer=types.ModuleType('lum_app.etl.writer')
def write_parquet_atomic(path,rows,*,metadata=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(json.dumps(rows).encode());return len(rows)
def parquet_columns(path):return [{'name':'id','data_type':'BIGINT'}]
def copy_file_atomic(src,dst):
    import shutil
    Path(dst).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst)
writer.write_parquet_atomic=write_parquet_atomic
writer.parquet_columns=parquet_columns
writer.copy_file_atomic=copy_file_atomic
sys.modules['lum_app.etl.writer']=writer
query=types.ModuleType('lum_app.storage.query')
query.QueryEngine=type('QueryEngine',(),{})
query.quote_identifier=lambda value:'"'+str(value)+'"'
sys.modules['lum_app.storage.query']=query
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.etl.cancellation import CancellationToken
from lum_app.etl.monthly import MonthlySummaryPipeline
import lum_app.etl.monthly as monthly
monthly.distinct_values=lambda files,column:[row[column] for path in files for row in json.loads(path.read_bytes())]
c=AppConfig()
c.auth.cas_url='fake-cas'
c.services.all_tax_no_url='tax'
c.services.monthly_production_url='production'
c.services.monthly_consumption_url='consumption'
c.services.monthly_irregularity_url='irregularity'
c.etl.max_workers=1;c.etl.monthly_checkpoint_every=1
class Client:
    def __init__(self,token=None):self.token=token;self.calls=[]
    def iter_pages(self,url,payload,*,page_size):
        self.calls.append(('tax',0))
        yield 1,[{'facilityGroupDetailId':91}],1
    def post_all_pages(self,url,payload,*,page_size):
        self.calls.append((url,payload['facilityGroupDetailId']))
        if url=='production' and self.token is not None:
            self.token.request()
        return [{'id':payload['facilityGroupDetailId']}]
root=RootLayout(Path(sys.argv[1]))
token=CancellationToken();first_client=Client(token)
first=MonthlySummaryPipeline(c,root,first_client).run('2026-09',cancellation=token)
assert first['status']=='stopped_partial',first
assert first['datasets']['production']['rows']==1
assert 'consumption' not in first['datasets']
assert first_client.calls==[('tax',0),('production',91)],first_client.calls
second_client=Client()
second=MonthlySummaryPipeline(c,root,second_client).run('2026-09',resume_run_id=first['run_id'])
assert second['run_id']==first['run_id']
assert second['status']=='success',second
assert second_client.calls==[('consumption',91),('irregularity',91)],second_client.calls
assert second['datasets']['production']['rows']==1
assert second['datasets']['consumption']['rows']==1
assert second['datasets']['irregularity']['rows']==1
'''


def test_monthly_stop_and_same_run_resume_without_optional_parquet(tmp_path):
    project_root=Path(__file__).resolve().parents[1]
    result=subprocess.run([sys.executable,'-c',RUNNER,str(tmp_path)],
                          text=True,capture_output=True,timeout=20,
                          env=dict(os.environ,PYTHONPATH=str(project_root/'src')))
    assert result.returncode==0, result.stdout+'\n'+result.stderr
