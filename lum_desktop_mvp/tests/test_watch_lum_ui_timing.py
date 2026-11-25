"""Timing wrappers of scripts/watch_lum_ui.py must not change behaviour."""
from __future__ import annotations

from pathlib import Path
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from watch_lum_ui import TimingRecorder, needs_stall_dump  # noqa: E402


class Sample:
    def value(self, x):
        return x * 2

    def boom(self):
        raise KeyError('x')


def test_wrapper_preserves_result_errors_and_thread_flag():
    rec = TimingRecorder()
    assert rec.patch(Sample, 'value') and rec.patch(Sample, 'boom')
    assert rec.patch(Sample, 'value')  # idempotent, not double wrapped
    assert Sample().value(3) == 6
    with pytest.raises(KeyError):
        Sample().boom()
    worker = threading.Thread(target=lambda: Sample().value(1))
    worker.start(); worker.join()
    ops = [(e['op'], e['main']) for e in rec.events]
    assert ops == [('Sample.value', True), ('Sample.boom', True), ('Sample.value', False)]
    assert rec.events[1]['error'] == 'KeyError'
    assert any('Sample.value' in line for line in rec.summary_lines())


def test_needs_stall_dump_threshold():
    assert needs_stall_dump(last_gui_beat=0, now=6, threshold=5, already_reported=False)
    assert not needs_stall_dump(last_gui_beat=0, now=6, threshold=5, already_reported=True)
    assert not needs_stall_dump(last_gui_beat=0, now=4, threshold=5, already_reported=False)


def test_install_timing_on_real_window_classes():
    pytest.importorskip('PySide6')
    from watch_lum_ui import install_timing
    rec = TimingRecorder()
    labels = install_timing(rec)
    assert 'catalog._read_all_runs' in labels and 'MonthlySummaryPage.reload' in labels
