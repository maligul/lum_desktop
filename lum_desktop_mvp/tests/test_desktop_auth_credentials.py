"""Desktop credentials must honor EPYS environment variables without displaying secrets."""
from lum_app.config import AuthConfig
from lum_app.desktop.credential_input import resolve_credentials


def test_empty_password_field_uses_configured_environment_secret():
    creds = resolve_credentials(
        AuthConfig(username_env='EPYS_USERNAME', password_env='EPYS_PASSWORD'),
        '', '', {'EPYS_USERNAME': 'env-user', 'EPYS_PASSWORD': 'hidden-token'},
    )
    assert creds.username == 'env-user'
    assert creds.password == 'hidden-token'


def test_explicit_input_takes_precedence_over_environment():
    creds = resolve_credentials(
        AuthConfig(username_env='EPYS_USERNAME', password_env='EPYS_PASSWORD'),
        'screen-user', 'screen-pass',
        {'EPYS_USERNAME': 'env-user', 'EPYS_PASSWORD': 'env-pass'},
    )
    assert (creds.username, creds.password) == ('screen-user', 'screen-pass')


def test_missing_credentials_are_rejected_by_existing_validation():
    creds = resolve_credentials(AuthConfig(), '', '', {})
    try:
        creds.validate()
    except Exception as exc:
        assert 'boş olamaz' in str(exc)
    else:
        raise AssertionError('Missing credentials must not be accepted')
