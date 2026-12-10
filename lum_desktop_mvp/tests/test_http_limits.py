"""v0.1.44: bounded silent waits for EPYS requests."""
from lum_app.api.client import ApiClient, CappedRetry
from lum_app.config import HttpConfig


class Provider:
    def get(self, force_refresh=False):
        return 'TGT-x'

    def invalidate(self):
        pass


def _retry(config):
    session = ApiClient(config, Provider())._new_session()
    return session.get_adapter('https://epys.example/').max_retries


def test_retry_after_header_is_capped():
    retry = _retry(HttpConfig(retry_after_max_seconds=45))
    assert isinstance(retry, CappedRetry)
    assert retry.parse_retry_after('3600') == 45
    assert retry.parse_retry_after('10') == 10
    # The cap survives urllib3's Retry.increment() -> new().
    assert retry.new(total=1).parse_retry_after('3600') == 45


def test_read_timeouts_are_retried_less_than_status_errors():
    retry = _retry(HttpConfig(max_attempts=5, read_attempts=2))
    assert retry.read == 1
    assert retry.status == 4
    assert retry.connect == 4


def test_worst_case_wait_is_reported():
    config = HttpConfig(connect_timeout_seconds=15, read_timeout_seconds=120,
                        max_attempts=3, read_attempts=2, retry_after_max_seconds=60)
    assert config.worst_case_request_seconds() == 3 * (15 + 120) + 2 * 60
