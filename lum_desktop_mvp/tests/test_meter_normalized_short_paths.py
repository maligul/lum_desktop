"""Regression: deep Windows/UNC network roots must not break normalized output."""
from pathlib import PureWindowsPath

from lum_app.etl.meter_output_paths import normalized_partition_target


def test_normalized_target_fits_classic_windows_unc_path_limit():
    # Representative long enterprise SMB root. The previous layout's final
    # target was > 260 characters for the same run ID and generation.
    root = PureWindowsPath('\\\\server.intra\\share') / ('long_parent_' * 7)
    run = (root / 'data' / 'approved_meter' / 'period=2026-10' /
           'run_id=r-20261111T161353-8afdc0b6')
    generation = 'a' * 32
    previous = (run / 'approved_meter_normalized' /
                f'generation={generation}' / 'part-0000.parquet')
    new = normalized_partition_target(run, generation, 0)
    assert len(str(previous)) >= 260
    # Reserve 20 characters for PyArrow's atomic sibling temp file name.
    assert len(str(new)) + 20 < 260
    assert str(new).endswith(r'\p0000.parquet')
    assert str(new).startswith(str(run))


def test_normalized_target_is_distinct_per_generation_and_partition():
    run = PureWindowsPath(r'C:\data\run')
    a = normalized_partition_target(run, 'a' * 32, 0)
    b = normalized_partition_target(run, 'a' * 32, 1)
    c = normalized_partition_target(run, 'b' * 32, 0)
    assert len({a, b, c}) == 3
    assert len(a.parent.parts) == len(b.parent.parts)
