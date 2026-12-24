"""24.12: `LUMDesktop.exe --self-check` proves a packaged build has every library it needs."""
import subprocess
import sys
from pathlib import Path


def test_self_check_passes_in_dev_env(tmp_path):
    from lum_app.selfcheck import run_self_check
    report = tmp_path / 'self_check.txt'
    assert run_self_check(report) == 0
    text = report.read_text(encoding='utf-8')
    assert 'TAMAM' in text and 'HATA' not in text
    for part in ('duckdb', 'pyarrow', 'IsolationForest', 'openpyxl', 'xlsxwriter', 'lum_app.risk.run'):
        assert part in text, part


def test_self_check_flag_skips_the_window(tmp_path):
    result = subprocess.run([sys.executable, '-c', 'import sys; from lum_app.desktop.app import main; '
                             'sys.exit(main())', '--self-check', f'--self-check-report={tmp_path / "r.txt"}'],
                            capture_output=True, text=True, timeout=180,
                            env={**__import__('os').environ, 'QT_QPA_PLATFORM': 'offscreen',
                                 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src')})
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'TAMAM' in (tmp_path / 'r.txt').read_text(encoding='utf-8')
