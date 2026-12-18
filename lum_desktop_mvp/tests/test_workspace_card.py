"""v0.1.48 T2: dated meter card — borrow per-period meter properties from Ekran 1."""
import pytest

from lum_app.analysis.workspace.fields import FieldCatalog, load_columns
from lum_app.analysis.workspace.planner import plan_report
from lum_app.analysis.workspace.report import Dim, FieldRef, Filter, ReportSpec, Value
from lum_app.analysis.workspace.runner import run_report
from lum_app.config import AppConfig
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.common_fields import DEFAULT_FIELDS
from lum_app.storage.query import QueryCancel, QueryEngine

CONS = ('monthly_summary', 'consumption')
AM = ('approved_meter', 'approved_meter')
HOURLY = ('hourly_detail', 'consumption')
FIELDS = {f.key: f for f in DEFAULT_FIELDS}
CARDS = (CONS,)
COMPANY = FieldRef(None, 'reading_company')


def _b(field, rule=''):
    return [{'field': field, 'part': 0, 'rule': rule}]


def _e(name, role='dimension', bindings=()):
    return {'display_name': name, 'role': role, 'bindings': list(bindings)}


SNAPSHOT = {'entries': {
    'monthly_summary': {'consumption': {
        'meterId': _e('Sayaç', bindings=_b('meter_id')),
        'eic': _e('EIC', bindings=_b('eic')),
        'meterReadingCompanyId': _e('Kurum', bindings=_b('reading_company')),
        'withdrawal': _e('Tüketim', 'measure'),
        '_lum_period': _e('Dönem', 'time', _b('period_month')),
    }},
    'approved_meter': {'approved_meter': {
        'meterId': _e('Sayaç', bindings=_b('meter_id')),
        'lossesWithdrawal': _e('Kayıplı çekiş', 'measure'),
        '_lum_period': _e('Dönem', 'time', _b('period_month')),
    }},
    'hourly_detail': {'consumption': {
        'eic': _e('EIC', bindings=_b('eic') + _b('meter_id', 'eic_to_meter_id')),
        'withdrawal': _e('Saatlik', 'measure'),
        '_lum_period': _e('Dönem', 'time', _b('period_month')),
    }},
}}


def _run(layout, group, dataset, rows, period):
    store = RunStore(layout, group, period)
    store.commit_batch({dataset: [{'_lum_source_id': 's', **r} for r in rows]},
                       [{'dataset': dataset, 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout, 'monthly_summary', 'consumption', [
        {'meterId': 1, 'eic': '40Z000000000001A', 'meterReadingCompanyId': 10, 'withdrawal': 1.0}],
         '2026-10')
    _run(layout, 'monthly_summary', 'consumption', [
        {'meterId': 1, 'eic': '40Z000000000001A', 'meterReadingCompanyId': 20, 'withdrawal': 1.0},
        {'meterId': 2, 'eic': '40Z000000000002B', 'meterReadingCompanyId': 30, 'withdrawal': 1.0},
        {'meterId': 2, 'eic': '40Z000000000002B', 'meterReadingCompanyId': 10, 'withdrawal': 1.0}],
         '2026-11')
    for period in ('2026-10', '2026-11'):
        _run(layout, 'approved_meter', 'approved_meter', [
            {'meterId': '1', 'lossesWithdrawal': 1.0}, {'meterId': '2', 'lossesWithdrawal': 2.0},
            {'meterId': '3', 'lossesWithdrawal': 4.0}], period)
    _run(layout, 'hourly_detail', 'consumption', [
        {'eic': '40Z000000000001A', 'withdrawal': 0.5}, {'eic': '40Z000000000001A', 'withdrawal': 0.25},
        {'eic': '40Z000000000002B', 'withdrawal': 2.0}], '2026-11')
    run_catalog = RunCatalog(layout)
    catalog = FieldCatalog.build(SNAPSHOT, FIELDS, load_columns(run_catalog))
    return layout, run_catalog, catalog, QueryEngine(threads=1), tmp_path / 'cache'


def _report(env, periods=('2026-11',), cards=CARDS, **spec):
    layout, run_catalog, catalog, engine, cache = env
    plan = plan_report(ReportSpec(periods=periods, **spec), catalog, run_catalog, engine, AppConfig(),
                       SNAPSHOT, FIELDS, meter_cards=cards)
    result = run_report(plan, engine, layout, cache, QueryCancel())
    connection = engine.connect()
    try:
        rows = connection.execute(f"SELECT * FROM read_parquet('{result.path}')").fetchall()
    finally:
        connection.close()
    return plan, result, rows


def test_card_gives_reading_company_to_approved_meter(env):
    plan, result, rows = _report(env, rows=(Dim(COMPANY),),
                                 values=(Value(FieldRef(AM, 'lossesWithdrawal'), 'sum', 'Onaylı'),))
    assert rows == [('(boş)', 4.0), ('10', 2.0), ('20', 1.0)]
    assert "Ekran 2 · Onaylı Sayaç (ham) 'Sayaç okuyan kurum' sayaç kartından " \
           "(Ekran 1 · Aylık Tüketim)" in plan.warnings


def test_card_by_eic_for_hourly(env):
    _plan, _result, rows = _report(env, rows=(Dim(COMPANY),),
                                   values=(Value(FieldRef(HOURLY, 'withdrawal'), 'sum', 'Saatlik'),))
    assert rows == [('10', 2.0), ('20', 0.75)]


def test_card_period_matters(env):
    _plan, _result, rows = _report(env, periods=('2026-10', '2026-11'),
                                   rows=(Dim(FieldRef(None, 'period_month')), Dim(COMPANY)),
                                   values=(Value(FieldRef(AM, 'lossesWithdrawal'), 'sum', 'Onaylı'),))
    assert ('2026-10', '10', 1.0) in rows and ('2026-11', '20', 1.0) in rows


def test_card_duplicate_first_value_and_warning(env):
    """[RF-3] meter 2 has two companies in 2026-11: one value, totals not multiplied."""
    _plan, result, rows = _report(env, rows=(Dim(COMPANY),),
                                  values=(Value(FieldRef(AM, 'lossesWithdrawal'), 'sum', 'Onaylı'),))
    assert sum(r[1] for r in rows) == 7.0
    assert ("Sayaç kartı: 1 sayaçta dönem içinde birden fazla 'Sayaç okuyan kurum' değeri; "
            "en küçüğü alındı") in result.warnings


def test_card_used_for_filter(env):
    _plan, _result, rows = _report(env, filters=(Filter(COMPANY, 'eq', ('20',)),),
                                   values=(Value(FieldRef(AM, 'lossesWithdrawal'), 'sum', 'Onaylı'),))
    assert rows == [(1.0,)]


def test_no_card_when_table_binds_field_itself(env):
    plan, _result, rows = _report(env, rows=(Dim(COMPANY),),
                                  values=(Value(FieldRef(CONS, 'withdrawal'), 'sum', 'Tüketim'),))
    assert not any('sayaç kartından' in w for w in plan.warnings)
    assert rows == [('10', 1.0), ('20', 1.0), ('30', 1.0)]


def test_without_cards_table_is_excluded(env):
    plan, _result, rows = _report(env, cards=(), rows=(Dim(COMPANY),),
                                  values=(Value(FieldRef(AM, 'lossesWithdrawal'), 'sum', 'Onaylı'),))
    assert any("ile kırılamaz" in w for w in plan.warnings)
