from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'watch_lum_ui.py'
spec = importlib.util.spec_from_file_location('lum_watch_ui', SCRIPT)
mod = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(mod)


def test_reports_one_stall_then_waits_for_recovery():
    assert mod.needs_stall_dump(last_gui_beat=100.0, now=105.0, threshold=4.0, already_reported=False)
    assert not mod.needs_stall_dump(last_gui_beat=100.0, now=110.0, threshold=4.0, already_reported=True)
    assert not mod.needs_stall_dump(last_gui_beat=110.0, now=111.0, threshold=4.0, already_reported=False)
