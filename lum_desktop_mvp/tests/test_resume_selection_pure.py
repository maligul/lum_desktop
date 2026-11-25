from types import SimpleNamespace
import pytest
from lum_app.desktop.resume_selection import group_for_job, validate_resume_selection


def test_job_group_routes_without_changing_pipeline_identity():
    assert group_for_job('monthly')=='monthly_summary'
    assert group_for_job('hourly_consumption')=='hourly_detail'
    assert group_for_job('hourly_phase_meter')=='approved_meter_phase_hourly'


def test_resume_rejects_mismatched_job_period_and_mode():
    run=SimpleNamespace(group='hourly_detail',period='2026-09',status='stopped_partial',run_id='r-1')
    parameters={'pipeline':'hourly_detail','refresh_mode':'missing','datasets':['consumption'], 'source_run_ids':{'consumption':'r-summary'}}
    validate_resume_selection(run,'hourly_consumption','2026-09','missing',parameters)
    for job,period,mode in [('hourly_production','2026-09','missing'),
                            ('hourly_consumption','2026-08','missing'),
                            ('hourly_consumption','2026-09','full')]:
        with pytest.raises(ValueError):
            validate_resume_selection(run,job,period,mode,parameters)


def test_approved_meter_resume_refuses_supplied_pairs_without_original_inputs():
    from types import SimpleNamespace
    from lum_app.desktop.resume_selection import validate_resume_selection
    run = SimpleNamespace(group='approved_meter', period='2026-09', status='stopped_partial')
    with pytest.raises(ValueError, match='kaynak|manuel|input|eski'):
        validate_resume_selection(run, 'approved_meter', '2026-09', 'missing', {
            'pipeline': 'approved_meter', 'request_source': 'supplied_pairs',
            'input_fingerprint': 'abc',
        })


def test_hourly_resume_rejects_switching_dataset_or_mode():
    from types import SimpleNamespace
    from lum_app.desktop.resume_selection import validate_resume_selection
    run = SimpleNamespace(group='hourly_detail', period='2026-09', status='stopped_partial')
    params = {'pipeline': 'hourly_detail', 'refresh_mode': 'missing',
              'datasets': ['production'], 'source_run_ids': {'production': 'source-r'}}
    validate_resume_selection(run, 'hourly_production', '2026-09', 'missing', params)
    with pytest.raises(ValueError):
        validate_resume_selection(run, 'hourly_consumption', '2026-09', 'missing', params)
    with pytest.raises(ValueError):
        validate_resume_selection(run, 'hourly_production', '2026-09', 'full', params)


def test_approved_meter_resume_requires_pinned_summary_source():
    from types import SimpleNamespace
    from lum_app.desktop.resume_selection import validate_resume_selection
    run = SimpleNamespace(group='approved_meter', period='2026-09', status='stopped_partial')
    with pytest.raises(ValueError, match='kaynak|ozet|Run'):
        validate_resume_selection(run, 'approved_meter', '2026-09', 'missing', {
            'pipeline': 'approved_meter', 'request_source': 'monthly_summary',
        })


def test_approved_meter_resume_is_incompatible_with_full_refresh_label():
    from types import SimpleNamespace
    run = SimpleNamespace(group='approved_meter', period='2026-09', status='stopped_partial')
    params={'pipeline':'approved_meter','request_source':'monthly_summary',
            'summary_run_id':'r-summary'}
    validate_resume_selection(run,'approved_meter','2026-09','missing',params)
    with pytest.raises(ValueError, match='eksik|tam|yenileme|mode'):
        validate_resume_selection(run,'approved_meter','2026-09','full',params)
