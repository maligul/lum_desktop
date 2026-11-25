import pytest
pytest.importorskip('pyarrow')
from test_hourly_stop_resume import _setup, FakeClient
from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.etl.cancellation import CancellationToken


def test_stop_while_writer_busy_waits_for_committed_outcomes(tmp_path, monkeypatch):
    config,layout,_=_setup(tmp_path,[1,2,3])
    config.etl.hourly_checkpoint_every=1
    token=CancellationToken()
    client=FakeClient(token)
    run=HourlyDetailPipeline(config,layout,client).run('2026-09',datasets=('production',),
                         refresh_mode='full',cancellation=token)
    assert run['datasets']['production']['rows']==2
    assert run['status']=='stopped_partial'
