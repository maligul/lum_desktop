from datetime import UTC, datetime, timedelta
import importlib.util
import json
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    'diagnose_fetch_stall', Path(__file__).resolve().parents[1] / 'scripts' / 'diagnose_fetch_stall.py')
module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(module)


def test_normalize_error_hides_tickets_and_groups_ids():
    text = module.normalize_error('HTTP 503 id 1234567 TGT-abc.def  ST-9')
    assert 'TGT-abc' not in text and 'ST-9' not in text
    assert text == 'HTTP 503 id # <TICKET> <TICKET>'


def test_running_run_without_recent_checkpoint_is_flagged(tmp_path):
    now = datetime.now(UTC)
    batches = tmp_path / '_batches'
    batches.mkdir()
    for index, minutes in enumerate((90, 60, 45)):
        (batches / f'{index}.json').write_text(json.dumps({
            'committed_at': (now - timedelta(minutes=minutes)).isoformat(),
            'outcomes': [{'dataset': 'consumption', 'source_id': str(index),
                          'status': 'error' if index else 'success', 'error': 'HTTP 429'}],
        }), encoding='utf-8')
    lines = module.summarize_run({'run_id': 'r', 'status': 'running'}, batches, now)
    text = '\n'.join(lines)
    assert 'checkpoint sayisi=3' in text
    assert '20 dk+ yeni checkpoint yok' in text
    assert 'error=2, success=1' in text
    assert '2 x HTTP 429' in text


def test_service_message_survives_and_correlation_id_is_dropped():
    a = ('Webservis isteği başarısız: HTTP 400 (POST https://x/list-facility-consumption-hourly-details); '
         'servis yanıtı: {"status": "400 BAD_REQUEST", "correlationId": "ab12-cd34", '
         '"errors": [{"errorMessage": "Tesis detayı bulunamadı"}]}')
    b = a.replace('ab12-cd34', 'ff99-0000')
    assert module.normalize_error(a) == module.normalize_error(b)
    assert 'Tesis detayı bulunamadı' in module.normalize_error(a)
    assert 'correlationId' not in module.normalize_error(a)


def test_hourly_run_pinned_to_older_summary_is_flagged():
    hourly = {'group': 'hourly_detail', 'period': '2026-11',
              'parameters': {'source_run_ids': {'consumption': 'r-old'}}}
    summaries = [
        {'run_id': 'r-old', 'status': 'success', 'started_at': '2026-12-08T09:00:00+00:00'},
        {'run_id': 'r-new', 'status': 'success', 'started_at': '2026-12-10T07:00:00+00:00'},
        {'run_id': 'r-failed', 'status': 'failed', 'started_at': '2026-12-10T08:00:00+00:00'},
    ]
    text = '\n'.join(module.pinned_source_lines(hourly, summaries))
    assert 'r-old' in text and 'EN YENI DEGIL' in text and 'r-new' in text
    fresh = dict(hourly, parameters={'source_run_ids': {'consumption': 'r-new'}})
    assert 'en yeni' in '\n'.join(module.pinned_source_lines(fresh, summaries))


def test_columns_missing_in_some_batches_are_reported():
    batches = [
        {'files': {'consumption': [{'columns': [{'name': 'id'}, {'name': 'company.name'}]}]}},
        {'files': {'consumption': [{'columns': [{'name': 'id'}, {'name': 'company'}]}]}},
    ]
    gaps = module.column_gaps(batches)
    assert gaps == {'consumption': {'company', 'company.name'}}


def test_rate_line_counts_sources_per_second():
    from datetime import UTC, datetime, timedelta
    start = datetime(2026, 12, 10, tzinfo=UTC)
    assert module.rate_text([start, start + timedelta(seconds=100)], 1000) == '10.0 kaynak/sn'


def test_v3_reports_not_found_latency_and_adaptive(tmp_path):
    from datetime import UTC, datetime
    import json
    batches = tmp_path / '_batches'
    batches.mkdir()
    now = datetime.now(UTC)
    (batches / 'b.json').write_text(json.dumps({'committed_at': now.isoformat(), 'outcomes': [
        {'dataset': 'consumption', 'source_id': '1', 'status': 'success', 'seconds': 1.0},
        {'dataset': 'consumption', 'source_id': '2', 'status': 'success', 'seconds': 3.0},
        {'dataset': 'consumption', 'source_id': '3', 'status': 'not_found', 'seconds': 0.5,
         'error': '{"errors": [{"errorCode": "(VAL)LUY-389", "errorMessage": "yok"}]}'},
    ]}), encoding='utf-8')
    manifest = {'run_id': 'r', 'status': 'success',
                'adaptive_concurrency': {'initial': 20, 'peak': 28, 'final': 24, 'maximum': 30,
                                         'changes': 5}}
    text = '\n'.join(module.summarize_run(manifest, batches, now))
    assert 'istek suresi (v0.1.45+): ortalama 1.50 sn' in text
    assert 'uyarlamali paralellik: baslangic 20, en yuksek 28, son 24' in text
    assert 'veri yok (EPYS, hata sayilmaz): (VAL)LUY-389=1' in text
    assert 'not_found=1' in text
