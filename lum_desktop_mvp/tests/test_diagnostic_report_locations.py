"""A successful diagnostic must reveal exactly where it saved its files."""
from pathlib import Path

from lum_app.storage.report_locations import diagnostic_report_location_lines


def test_paths_are_displayed_as_complete_local_filenames():
    folder = Path('C:/Users/example/AppData/Local/LUMDesktop/cache/merge_diagnostics/run-1')
    lines = diagnostic_report_location_lines({
        'directory': folder,
        'summary': folder / 'summary.json',
        'examples': folder / 'examples.csv',
        'details': folder / 'unmatched_details.parquet',
    })
    assert len(lines) == 4
    assert str(folder) in lines[0]
    assert str(folder / 'summary.json') in lines[1]
    assert str(folder / 'examples.csv') in lines[2]
    assert str(folder / 'unmatched_details.parquet') in lines[3]
    assert 'maskeli' in lines[2].lower()
