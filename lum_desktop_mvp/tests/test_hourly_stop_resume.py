from collections import Counter
import pytest
pytest.importorskip('pyarrow')
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.etl.run_store import RunStore
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.cancellation import CancellationToken


def _setup(tmp_path, ids):
    config=AppConfig()
    config.auth.cas_url = "https://cas.example.invalid"
    config.services.hourly_production_url='fake'
    config.etl.hourly_max_workers=1
    config.etl.hourly_pending_factor=1
    config.etl.hourly_checkpoint_every=1
    layout=RootLayout(tmp_path)
    parent=RunStore(layout,'monthly_summary','2026-09')
    parent.commit_batch({'production':[{'id':x} for x in ids]}, [])
    parent.finish()
    return config,layout,parent


class FakeClient:
    def __init__(self,token=None): self.token=token;self.calls=[]
    def post_all_pages(self,url,payload,*,page_size):
        source_id=payload['id']
        self.calls.append(source_id)
        if self.token is not None and len(self.calls)==2:
            self.token.request()
        return [{'id':source_id,'value':1}]


def test_stop_after_two_ids_does_not_submit_third(tmp_path):
    c,layout,parent=_setup(tmp_path,[1,2,3,4])
    token=CancellationToken();client=FakeClient(token)
    manifest=HourlyDetailPipeline(c,layout,client).run('2026-09',datasets=('production',),
                    refresh_mode='full',cancellation=token)
    assert manifest['status']=='stopped_partial'
    # DISTINCT from DuckDB has no ORDER BY; stop after two IDs regardless of order.
    assert len(client.calls)==2
    assert len(set(client.calls))==2
    assert set(client.calls).issubset({1,2,3,4})
    assert manifest['datasets']['production']['rows']==2


def test_resume_hourly_same_run_without_duplicate_source_ids(tmp_path):
    c,layout,parent=_setup(tmp_path,[1,2,3,4])
    token=CancellationToken(); client=FakeClient(token)
    first=HourlyDetailPipeline(c,layout,client).run('2026-09',datasets=('production',),
                        refresh_mode='full',cancellation=token)
    fresh=FakeClient()
    resumed=HourlyDetailPipeline(c,layout,fresh).run('2026-09',datasets=('production',),
                        refresh_mode='full',resume_run_id=first['run_id'])
    assert resumed['run_id']==first['run_id']
    assert first['datasets']['production']['rows']==2
    assert len(client.calls)==2
    assert len(fresh.calls)==2
    # All four IDs exactly once across stop/resume, whatever DISTINCT returned first.
    assert Counter(client.calls + fresh.calls)==Counter([1,2,3,4])
    assert resumed['datasets']['production']['rows']==4
    assert resumed['status']=='success'


def test_resume_uses_pinned_original_upstream_run_not_latest(tmp_path):
    c,layout,parent=_setup(tmp_path,[1,2,3])
    token=CancellationToken();client=FakeClient(token)
    first=HourlyDetailPipeline(c,layout,client).run('2026-09',datasets=('production',),
                        refresh_mode='full',cancellation=token)
    newer=RunStore(layout,'monthly_summary','2026-09')
    newer.commit_batch({'production':[{'id':999}]},[])
    newer.finish()
    fresh=FakeClient()
    final=HourlyDetailPipeline(c,layout,fresh).run('2026-09',datasets=('production',),
                        refresh_mode='full',resume_run_id=first['run_id'])
    assert len(client.calls)==2
    assert len(fresh.calls)==1
    assert Counter(client.calls + fresh.calls)==Counter([1,2,3])
    assert 999 not in fresh.calls
    assert final['datasets']['production']['rows']==3
    assert final['parameters']['source_run_ids']['production']==parent.run_id
