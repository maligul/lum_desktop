"""Preview keeps reporting liveness while safely scanning a large run."""
import json

from lum_app.paths import RootLayout
from lum_app.storage.trash_inventory import build_deletion_inventory


def test_inventory_emits_bounded_progress_and_preserves_files(tmp_path):
    layout = RootLayout(tmp_path)
    run_dir = layout.run_data_dir('monthly_summary', '2026-09', 'r-progress')
    run_dir.mkdir(parents=True)
    files = []
    for number in range(280):
        part = run_dir / f'part-{number:04d}.parquet'
        part.write_bytes(b'PAR1')
        files.append(part.relative_to(layout.root).as_posix())
    manifest = layout.run_manifest_path('r-progress')
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'run_id': 'r-progress', 'group': 'monthly_summary', 'period': '2026-09',
        'status': 'success', 'datasets': {'production': {'files': files}},
    }), encoding='utf-8')

    events = []
    result = build_deletion_inventory(layout, 'r-progress', progress=lambda phase, count: events.append((phase, count)))

    assert result.file_count == 280
    assert result.total_bytes == 1120
    assert ('files', 280) in events
    assert ('references', 1) in events
    assert any(phase == 'files' and count > 0 and count < 280 for phase, count in events)
    assert len(events) < 30  # UI must not receive 280 signals / run
    assert (run_dir / 'part-0000.parquet').read_bytes() == b'PAR1'
