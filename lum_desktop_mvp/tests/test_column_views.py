"""v0.1.41 D1: column views (order + hidden), local store, engine/export selection."""
from __future__ import annotations

import json

import pytest

from lum_app.storage.column_views import ColumnView, ColumnViewStore, apply_view

AVAILABLE = ('a', 'b', 'c', 'd')


def test_default_view_shows_all_in_source_order():
    assert apply_view(ColumnView(), AVAILABLE) == AVAILABLE


def test_order_and_hidden_applied():
    view = ColumnView(order=('c', 'a', 'b', 'd'), hidden=frozenset({'b'}))
    assert apply_view(view, AVAILABLE) == ('c', 'a', 'd')


def test_unknown_names_ignored_and_new_columns_appended_visible():
    view = ColumnView(order=('z', 'b', 'a'), hidden=frozenset({'z', 'c'}))
    # 'd' is new for this view -> appended visible; 'c' stays hidden.
    assert apply_view(view, AVAILABLE) == ('b', 'a', 'd')


def test_all_hidden_falls_back_to_all_columns():
    view = ColumnView(order=AVAILABLE, hidden=frozenset(AVAILABLE))
    assert apply_view(view, AVAILABLE) == AVAILABLE


def test_store_round_trip_last_and_named(tmp_path):
    store = ColumnViewStore(tmp_path / 'cache')
    view = ColumnView(order=('b', 'a'), hidden=frozenset({'c'}))
    store.save_last('MonthlySummaryPage:production', view)
    store.save_named('MonthlySummaryPage:production', 'Kısa', view)
    again = ColumnViewStore(tmp_path / 'cache')
    assert again.last('MonthlySummaryPage:production') == view
    assert again.named('MonthlySummaryPage:production') == {'Kısa': view}
    assert again.last('other') == ColumnView()
    again.delete_named('MonthlySummaryPage:production', 'Kısa')
    assert ColumnViewStore(tmp_path / 'cache').named('MonthlySummaryPage:production') == {}


def test_corrupt_store_never_blocks_viewing(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    (cache / 'column_views.json').write_text('{broken', encoding='utf-8')
    store = ColumnViewStore(cache)
    assert store.last('x') == ColumnView()
    store.save_last('x', ColumnView(hidden=frozenset({'a'})))   # recovers by rewriting
    data = json.loads((cache / 'column_views.json').read_text(encoding='utf-8'))
    assert data['schema_version'] == 1


def test_empty_view_name_rejected(tmp_path):
    with pytest.raises(ValueError):
        ColumnViewStore(tmp_path).save_named('x', '  ', ColumnView())


# ---------------------------------------------------------------- engine/export

duckdb = pytest.importorskip('duckdb')
SOURCE = "SELECT * FROM (VALUES (1, 'x', 10.5), (2, 'y', 20.0)) t(id, name, mwh)"


def test_engine_selection_keeps_selected_order():
    from lum_app.storage.query import QueryEngine
    engine = QueryEngine(threads=1)
    result = engine.page(SOURCE, (), selected_columns=('mwh', 'id'), order_by='id')
    assert [c.name for c in result.columns] == ['mwh', 'id']
    assert result.rows[0] == (10.5, 1)


def test_engine_rejects_unknown_selected_column():
    from lum_app.errors import ConfigurationError
    from lum_app.storage.query import QueryEngine
    with pytest.raises(ConfigurationError):
        QueryEngine(threads=1).page(SOURCE, (), selected_columns=('nope',))


def test_filter_on_hidden_column_still_works():
    from lum_app.storage.query import FilterSpec, QueryEngine
    engine = QueryEngine(threads=1)
    result = engine.page(SOURCE, (FilterSpec('name', 'equals', 'y'),), selected_columns=('id',))
    assert result.rows == ((2,),)


def test_export_uses_selection_order_and_header_mode(tmp_path):
    openpyxl = pytest.importorskip('openpyxl')
    from lum_app.storage.export import ExcelExporter
    from lum_app.storage.query import QueryEngine
    exporter = ExcelExporter(QueryEngine(threads=1))
    labels = {'mwh': 'Üretim (MWh)', 'id': 'Tesis'}
    out = tmp_path / 'a.xlsx'
    exporter.export(SOURCE, (), out, max_rows=None, header_labels=labels,
                    selected_columns=('mwh', 'id'))
    sheet = openpyxl.load_workbook(out).active
    assert [c.value for c in sheet[1]] == ['Üretim (MWh)', 'Tesis']
    assert [c.value for c in sheet[2]] == [10.5, 1]
    raw = tmp_path / 'b.xlsx'
    exporter.export(SOURCE, (), raw, max_rows=None, header_labels=labels,
                    selected_columns=('mwh', 'id'), raw_headers=True)
    assert [c.value for c in openpyxl.load_workbook(raw).active[1]] == ['mwh', 'id']
