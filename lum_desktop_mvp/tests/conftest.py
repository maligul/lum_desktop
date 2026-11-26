import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


import time
import pytest


@pytest.fixture
def wait_for_qt():
    """Wait for an observable result while allowing queued Qt signals to run."""
    def wait(predicate, timeout=5):
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QApplication.instance().processEvents()
            if predicate():
                return
            time.sleep(.005)
        assert predicate(), "Qt result did not arrive"
    return wait


def warm_gui_catalog(layout) -> None:
    """v0.1.35: GUI pages list runs from MainWindow's background snapshot.

    Tests that build a page *without* MainWindow load that snapshot first,
    as MainWindow does at start-up, so selectors fill synchronously.
    """
    from lum_app.storage.catalog import RunCatalog
    catalog = RunCatalog(layout, cache_ttl=10.0, background=True)
    catalog.invalidate_cache()
    catalog.request_refresh()
    assert catalog.wait_until_idle(5), 'background catalog refresh did not finish'
