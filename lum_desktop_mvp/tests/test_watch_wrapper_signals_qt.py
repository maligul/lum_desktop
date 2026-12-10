"""v0.1.44.1: the timing wrapper of watch_lum_ui must not change slot arity.

Qt passes a combo's currentIndexChanged(int) to a *args wrapper; the wrapped
source_changed(self) then raised TypeError, so under the watcher switching
Üretim/Tüketim did nothing (10.12 terminal output).
"""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication, QComboBox

_SPEC = importlib.util.spec_from_file_location(
    'watch_lum_ui', Path(__file__).resolve().parents[1] / 'scripts' / 'watch_lum_ui.py')
watch = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(watch)


def _timer():
    for name in dir(watch):
        candidate = getattr(watch, name)
        if isinstance(candidate, type) and hasattr(candidate, 'wrap') and hasattr(candidate, 'patch'):
            return candidate()
    raise AssertionError('timer class not found')


def test_wrapped_slot_ignores_extra_signal_arguments():
    QApplication.instance() or QApplication([])
    calls = []

    class Page:
        def source_changed(self):
            calls.append('ok')

    timer = _timer()
    assert timer.patch(Page, 'source_changed')
    page = Page()
    combo = QComboBox()
    combo.addItems(['Üretim', 'Tüketim'])
    combo.currentIndexChanged.connect(page.source_changed)
    combo.setCurrentIndex(1)
    assert calls == ['ok']
    page.source_changed()          # direct call still works
    assert calls == ['ok', 'ok']


def test_wrapped_function_keeps_arguments_it_accepts():
    timer = _timer()
    wrapped = timer.wrap('x', lambda a, b=2, *rest: (a, b, rest))
    assert wrapped(1, 3, 4) == (1, 3, (4,))
    assert timer.wrap('y', lambda a: a)(5, 6) == 5
