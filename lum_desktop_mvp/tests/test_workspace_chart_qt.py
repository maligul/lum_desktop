"""v0.1.48 T3: chart view of a report result."""
import pytest

pytest.importorskip('PySide6.QtCharts')
from PySide6.QtWidgets import QApplication

from lum_app.desktop.workspace_chart import ChartView

COLUMNS = ('Kurum', 'Kurum adı', 'Üretim', 'Onaylı')
ROWS = [('10', 'Alfa', 5.0, 1.0), ('20', 'Beta', 2.0, None)]


@pytest.fixture
def view():
    app = QApplication.instance() or QApplication([])
    widget = ChartView()
    yield widget
    widget.close()


def test_bar_series_from_values(view):
    view.show_result(COLUMNS, ROWS, kind='bar', dims=1)
    assert view.message == ''
    assert view.series_names() == ['Üretim', 'Onaylı']
    assert view.categories() == ['Alfa', 'Beta']        # label column is shown on the axis


def test_line_kind(view):
    view.show_result(COLUMNS, ROWS, kind='line', dims=1)
    assert view.kind == 'line' and view.series_names() == ['Üretim', 'Onaylı']


def test_caps_and_no_numeric_message(view):
    """[RF-4]"""
    many = [(str(i), float(i)) for i in range(800)]
    view.show_result(('Sayaç', 'Üretim'), many, kind='bar', dims=1)
    assert view.message == 'Grafikte ilk 500 değer gösteriliyor'
    assert len(view.categories()) == 500
    view.show_result(('Kurum', 'Ad'), [('1', 'a')], kind='bar', dims=1)
    assert view.message == 'Grafik için sayısal değer yok'
    assert view.series_names() == []
    wide = ('K',) + tuple(f'v{i}' for i in range(15))
    view.show_result(wide, [('a',) + tuple(float(i) for i in range(15))], kind='bar', dims=1)
    assert len(view.series_names()) == 12 and 'ilk 12 seri' in view.message


def test_no_dimension_uses_single_category(view):
    view.show_result(('Üretim',), [(3.0,)], kind='bar', dims=0)
    assert view.categories() == ['Toplam'] and view.series_names() == ['Üretim']


def test_save_png(view, tmp_path):
    view.resize(600, 400)
    view.show_result(COLUMNS, ROWS, kind='bar', dims=1)
    path = tmp_path / 'g.png'
    assert view.save_png(path) and path.stat().st_size > 1000
