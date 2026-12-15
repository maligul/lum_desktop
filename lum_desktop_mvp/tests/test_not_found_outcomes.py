"""v0.1.45: EPYS 'data not found' answers are a separate, completed status."""
import pytest

from lum_app.config import AppConfig, ConfigurationError, validate_config
from lum_app.etl.outcomes import COMPLETED_STATUSES, classify_error
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout

CODES = ('(VAL)LUY-154', '(VAL)LUY-389')
NOT_FOUND = ('Webservis isteği başarısız: HTTP 400 (POST https://x/hourly); servis yanıtı: '
             '{"status": "400 BAD_REQUEST", "errors": [{"errorCode": "(VAL)LUY-389", '
             '"errorMessage": "Saatlik detay kaydı bulunamadı. Değer: 2502852"}]}')
MIXED = NOT_FOUND.replace('}]}', '}, {"errorCode": "(VAL)RCORE-1042", "errorMessage": "x"}]}')


def test_only_pure_not_found_answers_are_reclassified():
    assert classify_error(NOT_FOUND, CODES) == 'not_found'
    assert classify_error(MIXED, CODES) == 'error'          # page-size error stays an error
    assert classify_error('Read timed out.', CODES) == 'error'
    assert classify_error(NOT_FOUND, ()) == 'error'
    assert 'not_found' in COMPLETED_STATUSES


def test_not_found_does_not_make_a_run_partial_and_is_not_retried(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = RunStore(layout, 'hourly_detail', '2026-11')
    store.commit_batch(
        {'consumption': [{'v': 1}],
         'errors': [{'_lum_source_id': '2', 'error': NOT_FOUND, 'error_kind': 'veri_yok'}]},
        [{'dataset': 'consumption', 'source_id': '1', 'status': 'success', 'row_count': 1},
         {'dataset': 'consumption', 'source_id': '2', 'status': 'not_found', 'error': NOT_FOUND}])
    assert ('consumption', '2') in store.completed_keys()
    assert store.finish()['status'] == 'success'


def test_hourly_page_size_limits():
    config = AppConfig()
    config.etl.hourly_page_size = 50000
    with pytest.raises(ConfigurationError, match='1.000'):
        validate_config(config)
    config.etl.hourly_page_size = 2000
    validate_config(config)
