"""A read lease must never create a missing shared root (v0.1.35, E0 no-write)."""
from __future__ import annotations

import pytest

from lum_app.errors import DatasetNotFoundError
from lum_app.paths import RootLayout
from lum_app.storage.run_use import run_read_lease


def test_lease_refuses_missing_root_without_creating_it(tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    with pytest.raises(DatasetNotFoundError):
        with run_read_lease(layout, ('r-1',)):
            pass
    assert not layout.root.exists()


def test_empty_lease_on_missing_root_also_creates_nothing(tmp_path):
    layout = RootLayout(tmp_path / 'shared')
    with pytest.raises(DatasetNotFoundError):
        with run_read_lease(layout, ()):
            pass
    assert not layout.root.exists()
