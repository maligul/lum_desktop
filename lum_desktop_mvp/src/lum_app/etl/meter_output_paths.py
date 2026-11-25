"""Stable, Windows/SMB-friendly output paths for derived approved-meter data.

Logical dataset names remain unchanged in manifests; only physical storage
uses a compact path. Existing normalized generation paths stay readable.
"""
from __future__ import annotations

import re
from pathlib import Path


def normalized_partition_target(run_dir: Path, generation: str, partition: int) -> Path:
    """Return a short, generation-isolated path for a derived Parquet partition."""
    if not re.fullmatch(r'[a-f0-9]{32}', generation):
        raise ValueError('Invalid normalized generation identifier')
    if not 0 <= partition <= 9999:
        raise ValueError('Normalized partition index out of range')
    # Do not use 'approved_meter_normalized/generation=<uuid>/part-0000.parquet':
    # even with a short temp name, that nested layout exceeds Windows MAX_PATH
    # for the enterprise UNC common root. The manifest retains the logical
    # dataset name and complete 32-character generation identity.
    return run_dir / '_n' / generation / f'p{partition:04d}.parquet'
