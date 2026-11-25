from lum_app.etl.cancellation import CancellationToken
from lum_app.etl.meter_requests import MeterRequestTask, fetch_approved_meter_task


def test_stop_with_grouped_request_preserves_successful_meter_ids():
    token = CancellationToken()
    task = MeterRequestTask(3, (101, 102))
    calls = []
    def request(ids):
        calls.append(ids)
        token.request()
        return [{'meterId': 101, 'version':'2026-09'}]
    result = fetch_approved_meter_task(task, request=request, prepare=dict,
                                       cancellation=token)
    assert [o['source_id'] for o in result.outcomes if o['status']=='success'] == [task.meter_key(101)]
    assert not any(o['source_id']==task.meter_key(102) for o in result.outcomes)
    assert calls == [(101,102)]


def test_stop_between_true_and_null_last_version_fallback_does_not_mark_empty():
    token = CancellationToken()
    called = []
    def request(ids):
        token.request()
        return []
    def null_request(ids):
        called.append(ids)
        return [{'meterId':ids[0]}]
    result = fetch_approved_meter_task(MeterRequestTask(3,(55,)),request=request,prepare=dict,
                                       request_without_last_version=null_request,cancellation=token)
    assert called==[]
    assert result.outcomes == []


def test_without_stop_retains_success_empty_and_batch_outcomes():
    result=fetch_approved_meter_task(MeterRequestTask(3,(101,102)),
        request=lambda ids: [{'meterId':101,'version':'2026-09'}] if len(ids)>1 else [],
        prepare=dict)
    assert [o['status'] for o in result.outcomes]==['success','success','empty']
