"""Test batch->single recovery without calling EPYS or writing Parquet."""

from lum_app.etl.meter_requests import (
    MeterRequestTask,
    fetch_approved_meter_task,
    pending_meter_tasks,
)


def sample_row(meter):
    return {'meterId': meter, 'effectiveDate': '2026-09-01T00:00:00+03:00', 'supply': 4}


def test_failed_ten_meter_batch_recovers_each_id_individually():
    calls = []

    def service(ids):
        calls.append(tuple(ids))
        if len(ids) > 1:
            raise RuntimeError('HTTP 400')
        if ids[0] == 5:
            raise RuntimeError('meter 5 unavailable')
        return [sample_row(ids[0])]

    task = MeterRequestTask(7, tuple(range(1, 11)))
    result = fetch_approved_meter_task(task, request=service, prepare=lambda row: row)
    assert calls[0] == tuple(range(1, 11))
    assert calls[1:] == [(i,) for i in range(1, 11)]
    assert len(result.rows) == 9
    assert [o for o in result.outcomes if o['status'] == 'error'][0]['source_id'] == 'mrc=7|meter=5'
    assert [o for o in result.outcomes if o['source_id'] == task.key][0]['status'] == 'partial'
    assert len(result.errors) == 1
    assert result.fallback_count == 10


def test_partial_batch_result_only_retries_missing_id():
    calls = []

    def service(ids):
        calls.append(tuple(ids))
        if len(ids) > 1:
            return [sample_row(v) for v in ids if v != 5]
        return [sample_row(ids[0])]

    task = MeterRequestTask(7, tuple(range(1, 11)))
    result = fetch_approved_meter_task(task, request=service, prepare=lambda row: row)
    assert calls == [tuple(range(1, 11)), (5,)]
    assert len(result.rows) == 10
    assert len(result.errors) == 0
    assert result.outcomes[0]['status'] == 'success'
    assert len([o for o in result.outcomes if o['status'] == 'success']) == 11
    assert result.fallback_count == 1


def test_empty_single_request_is_tracked_as_empty_not_error():
    def service(ids):
        return [sample_row(10)] if 10 in ids else []

    result = fetch_approved_meter_task(
        MeterRequestTask(3, (9, 10)), request=service, prepare=lambda row: row
    )
    assert len(result.rows) == 1
    assert any(o['source_id'] == 'mrc=3|meter=9' and o['status'] == 'empty'
               for o in result.outcomes)
    assert not result.errors


def test_bad_batch_row_retries_all_and_preserves_good_single_rows():
    def service(ids):
        if len(ids) > 1:
            return [sample_row(1), {'meterId': 2, 'effectiveDate': ''}]
        return [sample_row(ids[0])]

    def prepare(row):
        if not row.get('effectiveDate'):
            raise ValueError('effectiveDate required')
        return row

    result = fetch_approved_meter_task(
        MeterRequestTask(4, (1, 2)), request=service, prepare=prepare
    )
    assert len(result.rows) == 2
    assert result.fallback_count == 2


def test_resume_skips_saved_ids_from_partial_batch():
    tasks = [MeterRequestTask(7, (1, 2, 3)), MeterRequestTask(7, (4, 5))]
    completed = {('approved_meter', 'mrc=7|meter=1'),
                 ('approved_meter', 'mrc=7|meter=2'),
                 ('approved_meter', 'mrc=7|meters=4,5')}
    assert pending_meter_tasks(tasks, completed) == [MeterRequestTask(7, (3,))]
