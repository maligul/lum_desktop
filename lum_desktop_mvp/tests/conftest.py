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
