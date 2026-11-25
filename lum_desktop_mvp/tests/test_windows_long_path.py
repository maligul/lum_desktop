import os
from pathlib import Path

from lum_app.etl.writer import write_parquet_atomic


def test_parquet_atomic_write_near_windows_max_path(tmp_path: Path) -> None:
    """Eski uzun geçici adın MAX_PATH'i aştığı sınırda yazma tamamlanmalı."""

    parent = tmp_path
    while len(str(parent)) < 228:
        parent /= "d"
    target = parent / "part-00000.parquet"

    if os.name == "nt":
        old_style_temp = parent / ".part-00000.abcdefgh.parquet.tmp"
        assert len(str(target)) < 260
        assert len(str(old_style_temp)) >= 260

    count = write_parquet_atomic(
        target,
        [{"meterId": 201, "usageType": {"key": "GEN", "value": "Üretim"}}],
        metadata={"_lum_period": "2026-08"},
    )

    assert count == 1
    assert target.is_file()
