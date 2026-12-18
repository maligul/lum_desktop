"""v0.1.47 T3: drill-across planner (real DuckDB on small Parquet runs)."""
import pytest

from lum_app.analysis.workspace.fields import FieldCatalog, load_columns
from lum_app.analysis.workspace.planner import PlanError, plan_report
from lum_app.analysis.workspace.report import (
    Calc, Dim, FieldRef, Filter, ReportSpec, Value, ValueFilter,
)
from lum_app.config import AppConfig
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.common_fields import DEFAULT_FIELDS
from lum_app.storage.query import QueryEngine
from lum_app.storage.run_use import run_read_lease

PROD = ('monthly_summary', 'production')
CONS = ('monthly_summary', 'consumption')
AM = ('approved_meter', 'approved_meter')
HOURLY = ('hourly_detail', 'consumption')
FIELDS = {f.key: f for f in DEFAULT_FIELDS}
METER = FieldRef(None, 'meter_id')
COMPANY = FieldRef(None, 'reading_company')
PERIOD = FieldRef(None, 'period_month')
GROUP = FieldRef(None, 'facility_group')


def _run(layout, group, dataset, rows, period='2026-11'):
    store = RunStore(layout, group, period)
    store.commit_batch({dataset: rows}, [{'dataset': dataset, 'source_id': 's', 'status': 'success'}],
                       batch_name='b')
    store.finish()


def _b(field, part=0, rule=''):
    return {'field': field, 'part': part, 'rule': rule}


def _e(name, role='dimension', unit='', bindings=(), label_for='', agg=''):
    return {'display_name': name, 'role': role, 'unit': unit, 'bindings': list(bindings),
            'label_for': label_for, 'default_aggregation': agg}


SNAPSHOT = {'revision': 1, 'history': [], 'entries': {
    'monthly_summary': {
        'production': {
            'meterId': _e('Sayaç', bindings=[_b('meter_id')]),
            'meterReadingCompanyId': _e('Kurum ID', bindings=[_b('reading_company')]),
            'meterReadingCompany': _e('Kurum', label_for='reading_company'),
            'taxNo': _e('VKN', bindings=[_b('facility_group', 0)]),
            'groupNo': _e('Grup No', bindings=[_b('facility_group', 1)]),
            'supply': _e('Üretim', 'measure', 'kWh', agg='sum'),
            'city': _e('İl'),
            '_lum_period': _e('Dönem', 'time', bindings=[_b('period_month')]),
        },
        'consumption': {
            'meterId': _e('Sayaç', bindings=[_b('meter_id')]),
            'withdrawal': _e('Tüketim', 'measure', 'kWh', agg='sum'),
            'taxNo': _e('VKN', bindings=[_b('facility_group', 0)]),
            'groupNo': _e('Grup No', bindings=[_b('facility_group', 1)]),
            '_lum_period': _e('Dönem', 'time', bindings=[_b('period_month')]),
        },
    },
    'approved_meter': {'approved_meter': {
        'meterId': _e('Sayaç', bindings=[_b('meter_id')]),
        'meterReadingCompany.key': _e('Kurum ID', bindings=[_b('reading_company')]),
        'lossesSupply': _e('Kayıplı Veriş', 'measure', 'MWh', agg='sum'),
        'region': _e('Bölge'),
        '_lum_period': _e('Dönem', 'time', bindings=[_b('period_month')]),
    }},
    'hourly_detail': {'consumption': {
        'eic': _e('EIC', bindings=[_b('eic')]),
        'withdrawal': _e('Tüketim', 'measure', 'kWh', agg='sum'),
        '_lum_period': _e('Dönem', 'time', bindings=[_b('period_month')]),
    }},
}}


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout, 'monthly_summary', 'production', [
        {'_lum_source_id': 's', 'meterId': 1, 'meterReadingCompanyId': 10, 'meterReadingCompany': 'Alfa',
         'taxNo': '0123456789', 'groupNo': 1, 'supply': 100.0, 'city': 'Ankara'},
        {'_lum_source_id': 's', 'meterId': 2, 'meterReadingCompanyId': 10, 'meterReadingCompany': 'Alfa',
         'taxNo': '0123456789', 'groupNo': None, 'supply': 50.0, 'city': 'İzmir'},
        {'_lum_source_id': 's', 'meterId': 3, 'meterReadingCompanyId': 20, 'meterReadingCompany': 'Beta',
         'taxNo': '0999999999', 'groupNo': 2, 'supply': 7.0, 'city': 'Ankara'},
    ])
    _run(layout, 'monthly_summary', 'consumption', [
        {'_lum_source_id': 's', 'meterId': 1, 'withdrawal': 1.0, 'taxNo': '0123456789', 'groupNo': 1},
        {'_lum_source_id': 's', 'meterId': 1, 'withdrawal': 2.0, 'taxNo': '0123456789', 'groupNo': 1},
        {'_lum_source_id': 's', 'meterId': 1, 'withdrawal': 3.0, 'taxNo': '0123456789', 'groupNo': None},
    ])
    _run(layout, 'approved_meter', 'approved_meter', [
        {'_lum_source_id': 's', 'meterId': '1', 'meterReadingCompany.key': '10', 'lossesSupply': 0.1,
         'region': 'İç'},
        {'_lum_source_id': 's', 'meterId': ' 2 ', 'meterReadingCompany.key': '10', 'lossesSupply': 0.05,
         'region': 'Ege'},
        {'_lum_source_id': 's', 'meterId': '4', 'meterReadingCompany.key': '30', 'lossesSupply': 0.2,
         'region': 'İç'},
    ])
    run_catalog = RunCatalog(layout)
    catalog = FieldCatalog.build(SNAPSHOT, FIELDS, load_columns(run_catalog))
    engine = QueryEngine(threads=1)
    return layout, run_catalog, catalog, engine


def _plan(env, **spec):
    layout, run_catalog, catalog, engine = env
    base = dict(periods=('2026-11',))
    base.update(spec)
    return plan_report(ReportSpec(**base), catalog, run_catalog, engine, AppConfig(), SNAPSHOT, FIELDS)


def _rows(env, plan):
    layout, _rc, _c, engine = env
    with run_read_lease(layout, plan.run_ids):
        connection = engine.connect()
        try:
            cursor = connection.execute(plan.sql)
            names = [d[0] for d in cursor.description]
            return names, cursor.fetchall()
        finally:
            connection.close()


def _value(ref, agg, label):
    return Value(ref, agg, label)


def test_validate_errors_raise():
    with pytest.raises(PlanError, match='En az bir dönem'):
        plan_report(ReportSpec(), None, None, None, AppConfig(), SNAPSHOT, FIELDS)


def test_single_table_sum_by_common_dim(env):
    plan = _plan(env, rows=(Dim(COMPANY),), values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
    names, rows = _rows(env, plan)
    assert names == ['Sayaç okuyan kurum', 'Sayaç okuyan kurum adı', 'Üretim']
    assert rows == [('10', 'Alfa', 150.0), ('20', 'Beta', 7.0)]
    assert plan.warnings == ()


def test_drill_across_two_tables_no_row_multiplication(env):
    plan = _plan(env, rows=(Dim(METER),), values=(
        _value(FieldRef(CONS, 'withdrawal'), 'sum', 'Tüketim'),
        _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
        _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı')))
    names, rows = _rows(env, plan)
    assert names[0] == 'Sayaç'
    assert rows == [('1', 6.0, 100.0, 0.1), ('2', None, 50.0, 0.05),
                    ('3', None, 7.0, None), ('4', None, None, 0.2)]


def test_non_bound_dim_warns_and_leaves_nulls(env):
    plan = _plan(env, rows=(Dim(FieldRef(PROD, 'city')),), values=(
        _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
        _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı')))
    _names, rows = _rows(env, plan)
    assert rows == [('Ankara', 107.0, None), ('İzmir', 50.0, None)]
    assert "Ekran 2 · Onaylı Sayaç (ham) 'İl' ile kırılamaz; ortak alan değil" in plan.warnings


def test_own_field_filter_only_hits_its_table(env):
    """[RF-4]"""
    plan = _plan(env, rows=(Dim(COMPANY),),
                 filters=(Filter(FieldRef(AM, 'region'), 'eq', ('İç',)),),
                 values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
                         _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı')))
    _names, rows = _rows(env, plan)
    assert rows == [('10', 'Alfa', 150.0, 0.1), ('20', 'Beta', 7.0, None), ('30', None, None, 0.2)]
    assert "Filtre 'Bölge' yalnız: Ekran 2 · Onaylı Sayaç (ham)" in plan.warnings


def test_common_filter_hits_all_tables(env):
    plan = _plan(env, rows=(Dim(COMPANY),),
                 filters=(Filter(METER, 'in', ('1', '4')),),
                 values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
                         _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı')))
    _names, rows = _rows(env, plan)
    assert rows == [('10', 'Alfa', 100.0, 0.1), ('30', None, None, 0.2)]


def test_composite_key_null_part(env):
    """[RF-2] a NULL Grup No gives no facility_group key: '(boş)' in each table, not a match."""
    plan = _plan(env, rows=(Dim(GROUP),), values=(
        _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
        _value(FieldRef(CONS, 'withdrawal'), 'sum', 'Tüketim')))
    _names, rows = _rows(env, plan)
    assert rows == [('(boş)', 50.0, 3.0), ('0123456789|1', 100.0, 3.0), ('0999999999|2', 7.0, None)]


def test_year_grain_from_period(env):
    plan = _plan(env, rows=(Dim(PERIOD, 'year'),), values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
    names, rows = _rows(env, plan)
    assert names == ['Dönem (yıl)', 'Üretim'] and rows == [('2026', 157.0)]


def test_period_month_dim(env):
    plan = _plan(env, rows=(Dim(PERIOD),), values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
    assert _rows(env, plan)[1] == [('2026-11', 157.0)]


def test_monthly_table_cannot_go_to_hour(env):
    plan = _plan(env, rows=(Dim(PERIOD, 'hour'),), values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
    assert 'Ekran 1 · Aylık Üretim saat düzeyine inemez' in plan.warnings


def test_unit_mix_warns_and_unit_to_converts(env):
    values = (_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
              _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı'))
    plan = _plan(env, values=values)
    assert 'Birimler karışık: kWh, MWh — değer çipinden birim dönüştürün.' in plan.warnings
    plan = _plan(env, values=(Value(FieldRef(PROD, 'supply'), 'sum', 'Üretim', 'MWh'), values[1]))
    assert plan.warnings == ()
    assert _rows(env, plan)[1] == [(pytest.approx(0.157), pytest.approx(0.35))]


def test_summary_calc_difference(env):
    plan = _plan(env, rows=(Dim(METER),), values=(
        Value(FieldRef(PROD, 'supply'), 'sum', 'Üretim', 'MWh'),
        _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı')),
        calcs=(Calc('Fark', '[Üretim] - [Onaylı]', 'summary'),))
    names, rows = _rows(env, plan)
    assert names[-1] == 'Fark'
    assert rows[0][-1] == pytest.approx(0.0)


def test_row_calc_with_display_names(env):
    plan = _plan(env, values=(_value(FieldRef(PROD, 'Çift'), 'sum', 'Çift üretim'),),
                 calcs=(Calc('Çift', '[Üretim] * 2', 'row', PROD),))
    assert _rows(env, plan)[1] == [(314.0,)]


def test_value_filter_only_left_rows(env):
    """LÜM'de olup onaylıda olmayan sayaçlar."""
    plan = _plan(env, rows=(Dim(METER),), values=(
        _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),
        _value(FieldRef(AM, 'lossesSupply'), 'sum', 'Onaylı')),
        value_filters=(ValueFilter('Onaylı', 'empty'),))
    assert _rows(env, plan)[1] == [('3', 7.0, None)]


def test_missing_bound_column_warns(env):
    """[RF-1] bindings saved but the column is absent in the selected period's data."""
    plan = _plan(env, rows=(Dim(FieldRef(None, 'eic')),), values=(
        _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
    assert "Ekran 1 · Aylık Üretim 'EIC' ile kırılamaz; ortak alan değil" in plan.warnings
    layout = env[0]
    _run(layout, 'monthly_summary', 'consumption',
         [{'_lum_source_id': 's', 'withdrawal': 5.0}], period='2026-10')
    _run(layout, 'monthly_summary', 'production',
         [{'_lum_source_id': 's', 'meterId': 1, 'supply': 9.0}], period='2026-10')
    plan = _plan(env, periods=('2026-10',), rows=(Dim(METER),), values=(
        _value(FieldRef(CONS, 'withdrawal'), 'sum', 'Tüketim'),
        _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim')))
    assert 'Ekran 1 · Aylık Tüketim: bağlı sütun bu dönemde yok: meterId' in plan.warnings
    assert _rows(env, plan)[1] == [('1', None, 9.0)]


def test_no_data_for_period_warns(env):
    plan = _plan(env, values=(_value(FieldRef(HOURLY, 'withdrawal'), 'sum', 'Saatlik'),
                              _value(FieldRef(PROD, 'supply'), 'sum', 'Üretim')))
    assert 'Ekran 4 · Saatlik Tüketim: seçili dönemlerde veri yok' in plan.warnings
    assert _rows(env, plan)[1] == [(None, 157.0)]


def test_heavy_flag_and_pivot_info(env):
    assert _plan(env, values=(_value(FieldRef(HOURLY, 'withdrawal'), 'sum', 'S'),)).heavy is True
    plan = _plan(env, rows=(Dim(COMPANY),), columns=(Dim(FieldRef(PROD, 'city')),),
                 values=(_value(FieldRef(PROD, 'supply'), 'sum', 'Üretim'),))
    assert plan.heavy is False
    assert plan.pivot == 'İl' and plan.pivot_values == ('Üretim',)


def test_default_label_shows_converted_unit(env):
    plan = _plan(env, values=(Value(FieldRef(PROD, 'supply'), 'sum', '', 'MWh'),))
    assert plan.columns == ('Σ Üretim (Ekran 1 · Aylık Üretim) → MWh',)
