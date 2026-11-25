"""Do not silently use a QA CAS ticket against the production EPYS service."""
import pytest

from lum_app.api.environment import validate_cas_service_environment
from lum_app.errors import ConfigurationError


@pytest.mark.parametrize('cas,service', [
    ('https://cas-qa.epias.com.tr/cas', 'https://epys.epias.com.tr/reconciliation-unlicensed/v2'),
    ('https://cas.epias.com.tr/cas', 'https://epys-qa.epias.com.tr/reconciliation-unlicensed/v2'),
])
def test_known_qa_prod_mismatch_is_reported_before_network(cas, service):
    with pytest.raises(ConfigurationError, match='QA.*PROD|PROD.*QA'):
        validate_cas_service_environment(cas, service)


@pytest.mark.parametrize('cas,service', [
    ('https://cas-qa.epias.com.tr/cas', 'https://epys-qa.epias.com.tr/endpoint'),
    ('https://cas.epias.com.tr/cas', 'https://epys.epias.com.tr/endpoint'),
    ('https://internal-custom-gateway/cas', 'https://epys.epias.com.tr/endpoint'),
])
def test_matching_or_unknown_host_does_not_block(cas, service):
    validate_cas_service_environment(cas, service)
