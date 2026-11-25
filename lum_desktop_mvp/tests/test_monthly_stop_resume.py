"""Monthly cooperative stop tests use temporary Parquet and fake EPYS responses."""
import pytest
pytest.importorskip('pyarrow')
from lum_app.config import AppConfig
from lum_app.paths import RootLayout
from lum_app.etl.monthly import MonthlySummaryPipeline
from lum_app.etl.cancellation import CancellationToken
from lum_app.storage.catalog import RunCatalog


def _config():
    c=AppConfig()
    c.auth.cas_url = "https://cas.example.invalid"
    c.services.all_tax_no_url='fake-tax'
    c.services.monthly_production_url='fake-production'
    c.services.monthly_consumption_url='fake-consumption'
    c.services.monthly_irregularity_url='fake-irregularity'
    c.etl.max_workers=1
    c.etl.monthly_checkpoint_every=1
    return c


class FakeClient:
    def __init__(self, token=None): self.calls=[]; self.token=token; self.stop_during=None
    def iter_pages(self,url,payload,*,page_size):
        self.calls.append(('tax',1))
        yield 1, [{'facilityGroupDetailId': 91}], 2
        if self.stop_during=='tax': self.token.request(); self.token.raise_if_requested()
        self.calls.append(('tax',2))
        yield 2, [{'facilityGroupDetailId': 92}], 2
    def post_all_pages(self,url,payload,*,page_size):
        self.calls.append((url,payload['facilityGroupDetailId']))
        if self.stop_during=='production' and url=='fake-production': self.token.request()
        return [{'id':1}]


def test_stop_mid_tax_group_pages_does_not_checkpoint_partial_list(tmp_path):
    c=_config(); token=CancellationToken(); client=FakeClient(token); client.stop_during='tax'
    manifest=MonthlySummaryPipeline(c,RootLayout(tmp_path),client).run('2026-09',cancellation=token)
    assert manifest['status']=='stopped_empty'
    assert 'tax_groups' not in manifest['datasets']
    assert client.calls==[('tax',1)]


def test_stop_after_production_before_consumption_preserves_production_only(tmp_path):
    c=_config(); token=CancellationToken(); client=FakeClient(token); client.stop_during='production'
    manifest=MonthlySummaryPipeline(c,RootLayout(tmp_path),client).run('2026-09',cancellation=token)
    assert manifest['status']=='stopped_partial'
    assert manifest['datasets']['production']['rows']>0
    assert 'consumption' not in manifest['datasets']
    assert not any(call[0]=='fake-consumption' for call in client.calls)


def test_resume_requests_only_missing_facility_dataset_pairs(tmp_path):
    c=_config(); token=CancellationToken(); client=FakeClient(token); client.stop_during='production'
    pipe=MonthlySummaryPipeline(c,RootLayout(tmp_path),client)
    first=pipe.run('2026-09',cancellation=token)
    resumed=FakeClient()
    next_result=MonthlySummaryPipeline(c,RootLayout(tmp_path),resumed).run('2026-09',resume_run_id=first['run_id'])
    assert next_result['status']=='success'
    assert ('fake-production',91) not in resumed.calls
    assert ('fake-consumption',91) in resumed.calls
    assert next_result['run_id']==first['run_id']
