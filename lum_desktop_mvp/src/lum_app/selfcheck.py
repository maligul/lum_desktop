"""24.12: `LUMDesktop.exe --self-check` — does a packaged build have every library it needs?

PyInstaller only bundles what it can see being imported; a module imported late (scikit-learn
for K6, xlsxwriter for an export) is missing only when someone clicks that button. This runs
each library once, writes a report next to the EXE and returns 0 only if all of them worked.
Nothing on the shared root is read or written, and no web service is called.
"""
from __future__ import annotations

import importlib
import pkgutil
import sys
import tempfile
import traceback
from collections.abc import Callable
from pathlib import Path


def _duckdb() -> str:
    import duckdb
    value = duckdb.connect().execute('SELECT 40 + 2').fetchone()[0]
    assert value == 42
    return f'duckdb {duckdb.__version__}'


def _pyarrow(folder: Path) -> str:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    path = folder / 'check.parquet'
    pq.write_table(pa.table({'x': [1, 2, 3]}), path)
    assert pc.sum(pq.read_table(path).column('x')).as_py() == 6
    return f'pyarrow {pa.__version__} (parquet)'


def _sklearn() -> str:
    import numpy as np
    import sklearn
    from sklearn.ensemble import IsolationForest
    data = np.random.default_rng(0).normal(size=(200, 3))
    IsolationForest(n_estimators=10, random_state=0).fit(data).score_samples(data)
    return f'scikit-learn {sklearn.__version__} (IsolationForest)'


def _excel(folder: Path) -> str:
    import openpyxl
    import xlsxwriter
    book = openpyxl.Workbook()
    book.active.append(['a', 1])
    book.save(folder / 'a.xlsx')
    workbook = xlsxwriter.Workbook(str(folder / 'b.xlsx'))
    workbook.add_worksheet().write(0, 0, 'a')
    workbook.close()
    return f'openpyxl {openpyxl.__version__}, xlsxwriter {xlsxwriter.__version__}'


def _pandas() -> str:
    import pandas
    return f'pandas {pandas.__version__}'


def _qt() -> str:
    import PySide6
    from PySide6 import QtCharts, QtWidgets  # noqa: F401
    return f'PySide6 {PySide6.__version__}'


def _modules() -> str:
    import lum_app
    names = [m.name for m in pkgutil.walk_packages(lum_app.__path__, 'lum_app.')]
    for name in names:
        importlib.import_module(name)
    if 'lum_app.risk.run' not in names:       # walk_packages saw nothing: import the key ones directly
        for name in ('lum_app.risk.run', 'lum_app.desktop.main_window', 'lum_app.storage.query'):
            importlib.import_module(name)
            names.append(name)
    return f'{len(names)} uygulama modülü (lum_app.risk.run dahil)'


def run_self_check(report: Path | None = None) -> int:
    import lum_app
    if report is None:
        base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path.cwd()
        report = base / 'self_check.txt'
    lines = [f'LÜM Desktop {lum_app.__version__} öz denetimi', f'Python {sys.version.split()[0]}', '']
    failed = 0
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        checks: list[tuple[str, Callable[[], str]]] = [
            ('DuckDB', _duckdb), ('Arrow/Parquet', lambda: _pyarrow(folder)), ('K6 modeli', _sklearn),
            ('Excel', lambda: _excel(folder)), ('pandas', _pandas), ('Qt', _qt), ('Modüller', _modules)]
        for label, check in checks:
            try:
                lines.append(f'TAMAM  {label}: {check()}')
            except Exception:
                failed += 1
                lines.append(f'HATA   {label}:')
                lines += ['       ' + line for line in traceback.format_exc().rstrip().splitlines()]
    lines += ['', 'Sonuç: ' + ('HEPSİ TAMAM' if not failed else f'{failed} denetim başarısız')]
    text = '\n'.join(lines) + '\n'
    try:
        Path(report).write_text(text, encoding='utf-8')
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            print(text)
        except (OSError, UnicodeEncodeError):
            pass
    return 0 if not failed else 1
