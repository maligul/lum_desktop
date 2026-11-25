"""An empty isLastVersion=True response can hide existing meter versions."""
from lum_app.etl.meter_requests import MeterRequestTask, fetch_approved_meter_task


def row(meter_id, version, *, amount=1, start='2026-09-01T00:00:00+03:00'):
    return {'meterId': meter_id, 'version': version, 'effectiveDate': start,
            'withdrawal': amount, 'effectiveDateStart': start,
            'effectiveDateEnd': '2026-09-30T23:59:59+03:00'}


def test_missing_meter_is_retried_with_null_last_version_and_selects_latest():
    calls = []

    def normal_request(ids):
        calls.append(('true', ids))
        return [row(101, '2026-09-01T00:00:00+03:00', amount=8)] if 101 in ids else []

    def any_version(ids):
        calls.append(('null', ids))
        return [row(102, '2026-09-01T00:00:00+03:00', amount=4),
                row(102, '2026-09-12T00:00:00+03:00', amount=9),
                row(102, '2026-09-12T00:00:00+03:00', amount=5)]

    result = fetch_approved_meter_task(
        MeterRequestTask(7, (101, 102)), request=normal_request,
        request_without_last_version=any_version, prepare=lambda r: r,
    )
    assert calls == [('true', (101, 102)), ('true', (102,)), ('null', (102,))]
    assert [(r['meterId'], r['withdrawal']) for r in result.rows] == [(101, 8), (102, 9), (102, 5)]
    assert [o for o in result.outcomes if o['source_id'] == 'mrc=7|meter=102'][0][
        'is_last_version_fallback'] is True
    assert result.errors == []


def test_single_initial_empty_uses_null_fallback_without_repeat_true():
    calls = []

    def normal_request(ids):
        calls.append(('true', ids))
        return []

    def any_version(ids):
        calls.append(('null', ids))
        return [row(33, '2026-08-01T00:00:00+03:00', amount=1),
                row(33, '2026-09-04T00:00:00+03:00', amount=2)]

    result = fetch_approved_meter_task(MeterRequestTask(5, (33,)), request=normal_request,
                                        request_without_last_version=any_version, prepare=lambda r: r)
    assert calls == [('true',(33,)), ('null',(33,))]
    assert [r['withdrawal'] for r in result.rows] == [2]


def test_latest_version_chronological_not_string_order():
    def any_version(ids):
        return [row(33, '2026-09-02T08:00:00+03:00', amount=1),
                row(33, '2026-09-02T07:00:00+00:00', amount=2)]

    result = fetch_approved_meter_task(MeterRequestTask(1, (33,)),
        request=lambda ids: [], request_without_last_version=any_version,
        prepare=lambda r: r)
    # 07:00 UTC is 10:00 Turkey; it is later than 08:00 Turkey.
    assert [r['withdrawal'] for r in result.rows] == [2]


def test_no_null_fallback_when_true_already_returned_data():
    result = fetch_approved_meter_task(
        MeterRequestTask(4, (11, 12)),
        request=lambda ids: [row(i, '2026-09-01T00:00:00+03:00') for i in ids],
        request_without_last_version=lambda ids: (_ for _ in ()).throw(AssertionError('no call')),
        prepare=lambda r: r,
    )
    assert len(result.rows) == 2
    assert result.fallback_count == 0


def test_missing_version_from_null_response_is_logged_error_not_arbitrarily_selected():
    result = fetch_approved_meter_task(
        MeterRequestTask(4, (33,)), request=lambda ids: [],
        request_without_last_version=lambda ids: [{'meterId': 33, 'version': None}],
        prepare=lambda r: r,
    )
    assert result.rows == []
    assert [out for out in result.outcomes if out['source_id'] == 'mrc=4|meter=33'][0]['status'] == 'error'
    assert 'version' in result.errors[0]['error'].lower()
    assert result.errors[0]['request_name'] == 'approved_meter_latest_version_retry'


def test_empty_both_attempts_stays_empty_without_fake_data():
    result = fetch_approved_meter_task(
        MeterRequestTask(4, (33,)), request=lambda ids: [],
        request_without_last_version=lambda ids: [], prepare=lambda r: r,
    )
    assert result.rows == []
    assert [out for out in result.outcomes if out['source_id'] == 'mrc=4|meter=33'][0]['status'] == 'empty'
    assert result.errors == []
