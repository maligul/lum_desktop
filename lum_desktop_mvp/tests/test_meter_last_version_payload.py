"""The final retry deliberately sends JSON null, not false or a blank string."""
from lum_app.etl.meter_requests import build_approved_meter_payload


def test_secondary_request_uses_json_null_and_keeps_all_other_filter_fields():
    payload = build_approved_meter_payload(
        (1823999,), period='2026-09-01T00:00:00+03:00',
        meter_reading_company_id=7, page_size=10000,
        id_parameter='meterIds', last_version=None,
    )
    assert payload == {
        'page': {'number': 1, 'size': 10000},
        'period': '2026-09-01T00:00:00+03:00',
        'version': None, 'isLastVersion': None,
        'isRetrospective': False, 'meterIds': [1823999],
        'readStatus': True, 'meterReadingCompany': 7,
    }


def test_initial_request_retains_true_and_custom_meter_id_parameter():
    payload = build_approved_meter_payload(
        (1, 2), period='2026-09-01T00:00:00+03:00',
        meter_reading_company_id=2, page_size=200,
        id_parameter='ids', last_version=True,
    )
    assert payload['isLastVersion'] is True
    assert payload['ids'] == [1, 2]
    assert 'meterIds' not in payload
