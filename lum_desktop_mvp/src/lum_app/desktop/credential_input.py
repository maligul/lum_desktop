"""Resolve desktop credentials without showing or persisting environment secrets."""
from __future__ import annotations

import os
from collections.abc import Mapping

from lum_app.api.auth import Credentials
from lum_app.config import AuthConfig


def resolve_credentials(
    auth: AuthConfig, username: str, password: str,
    environ: Mapping[str, str] | None = None,
) -> Credentials:
    values = os.environ if environ is None else environ
    return Credentials(
        username=username.strip() or values.get(auth.username_env, '').strip(),
        password=password or values.get(auth.password_env, ''),
    )
