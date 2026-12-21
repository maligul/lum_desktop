"""v0.1.50 T3: Yerel önbellek panel."""
import time

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from lum_app.storage.catalog import RunCatalog
from lum_app.storage.mirror import LocalMirror
from test_mirror import env  # noqa: F401


def _wait(app, condition, seconds=10):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError('timeout')


@pytest.fixture
def panel(env):
    app = QApplication.instance() or QApplication([])
    layout, catalog, mirror, _ = env
    from lum_app.desktop.mirror_panel import MirrorPanel
    dialog = MirrorPanel(mirror, layout, RunCatalog(layout))
    _wait(app, lambda: not dialog.busy)
    yield app, dialog, mirror
    dialog.close()


def test_panel_prefetch_periods(panel):
    app, dialog, mirror = panel
    assert dialog.periods() == ['2026-11']
    dialog.prefetch(['2026-11'], ['hourly_detail'])
    _wait(app, lambda: not dialog.busy)
    assert mirror.usage()['runs'] == 1
    assert '1 çekim' in dialog.usage_label.text()


def test_panel_shows_usage_and_clears(panel):
    app, dialog, mirror = panel
    dialog.prefetch(['2026-11'], ['hourly_detail'])
    _wait(app, lambda: not dialog.busy)
    dialog.clear_cache()
    _wait(app, lambda: not dialog.busy)
    assert mirror.usage()['runs'] == 0 and '0 çekim' in dialog.usage_label.text()
