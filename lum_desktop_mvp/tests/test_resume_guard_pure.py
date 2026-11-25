from pathlib import Path
import pytest
from lum_app.etl.resume_state import validate_resume_identity, valid_batch_files


def test_resume_rejects_mismatched_period_group_and_parameters_without_writing():
    manifest = {'run_id':'r-123', 'group':'monthly_summary','period':'2026-09',
                'parameters':{'pipeline':'monthly_summary'},'status':'stopped_partial'}
    validate_resume_identity(manifest, 'r-123', 'monthly_summary','2026-09',
                             {'pipeline':'monthly_summary'})
    for group, period, parameters in [
        ('approved_meter','2026-09',{'pipeline':'monthly_summary'}),
        ('monthly_summary','2026-08',{'pipeline':'monthly_summary'}),
        ('monthly_summary','2026-09',{'pipeline':'other'}),
    ]:
        with pytest.raises(ValueError):
            validate_resume_identity(manifest,'r-123',group,period,parameters)


def test_missing_published_file_invalidates_completed_checkpoint(tmp_path):
    root = tmp_path / 'root'
    batch = {'files': {'production': [{'path':'data/production/part.parquet','rows':1}]},
             'outcomes':[{'dataset':'production','source_id':'10','status':'success'}]}
    assert not valid_batch_files(root,batch)
    file = root / 'data' / 'production' / 'part.parquet'
    file.parent.mkdir(parents=True)
    file.write_bytes(b'PAR1')
    assert valid_batch_files(root,batch)
    file.unlink()
    assert not valid_batch_files(root,batch)
    batch['files']['production'][0]['path'] = '../../outside.parquet'
    assert not valid_batch_files(root,batch)
