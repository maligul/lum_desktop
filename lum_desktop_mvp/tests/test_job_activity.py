"""The UI should show elapsed time even when the server is silent."""
from lum_app.desktop.job_activity import JobActivity


def test_status_reports_last_stage_and_running_seconds():
    job = JobActivity.started(at=100.0, stage='Sayaç kaynakları taranıyor')
    assert 'Sayaç kaynakları taranıyor' in job.describe(at=120.0)
    assert '20 sn' in job.describe(at=120.0)


def test_status_reports_long_silent_interval_without_claiming_stuck():
    job = JobActivity.started(at=100.0, stage='EPYS yanıtı bekleniyor')
    job.note('Normalizasyon', at=115.0)
    desc = job.describe(at=165.0)
    assert 'Normalizasyon' in desc
    assert '65 sn' in desc
    assert '50 sn önce' in desc


def test_status_handles_clock_reset_without_negative_seconds():
    job = JobActivity.started(at=200.0, stage='Başladı')
    assert '0 sn' in job.describe(at=195.0)
