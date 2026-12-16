"""v0.1.46: match check between tables on a common field."""
import pytest

from lum_app.config import AppConfig
from lum_app.errors import DatasetNotFoundError
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.common_fields import CommonFieldStore
from lum_app.storage.match_check import binding_columns, match_tables, rule_agreement
from lum_app.storage.query import QueryEngine


def _run(layout, group, dataset, rows, period='2026-11'):
    store = RunStore(layout, group, period)
    store.commit_batch({dataset: rows}, [{'dataset': dataset, 'source_id': 's', 'status': 'success'}],
                       batch_name='b')
    store.finish()


def _bind(*bindings):
    return {'display_name': 'x', 'bindings': [dict(field=f, part=p, rule=r) for f, p, r in bindings]}


@pytest.fixture
def env(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    _run(layout, 'monthly_summary', 'consumption', [
        {'_lum_source_id': 's', 'meterId': 12345, 'eic': '40Z000000012345K', 'taxNo': '0123456789', 'groupNo': 1},
        {'_lum_source_id': 's', 'meterId': 777, 'eic': '40X000000000778B', 'taxNo': '0123456789', 'groupNo': 2},
        {'_lum_source_id': 's', 'meterId': 9, 'eic': 'TESISAT-1', 'taxNo': '0999999999', 'groupNo': 1},
    ])
    _run(layout, 'approved_meter', 'approved_meter_normalized', [
        {'_lum_source_id': 's', 'meterId': '12345', 'taxNo': 123456789, 'groupNo': '1'},
        {'_lum_source_id': 's', 'meterId': ' 555 ', 'taxNo': 123456789, 'groupNo': '3'},
    ])
    entries = {
        'monthly_summary': {'consumption': {
            'meterId': _bind(('meter_id', 0, '')),
            'taxNo': _bind(('vkn', 0, ''), ('facility_group', 0, '')),
            'groupNo': _bind(('facility_group', 1, '')),
        }},
        'approved_meter': {'approved_meter_normalized': {
            'meterId': _bind(('meter_id', 0, '')),
            'taxNo': _bind(('facility_group', 0, '')),
            'groupNo': _bind(('facility_group', 1, '')),
        }},
    }
    snapshot = {'entries': entries}
    fields = CommonFieldStore(layout).fields(CommonFieldStore(layout).read())
    return layout, RunCatalog(layout), QueryEngine(threads=2), AppConfig(), snapshot, fields


def test_binding_columns_default_to_field_rules(env):
    *_, snapshot, fields = env
    assert binding_columns(snapshot, fields, 'monthly_summary', 'consumption', 'facility_group') == [
        (0, 'taxNo', 'vkn'), (1, 'groupNo', 'text_id')]


def test_meter_id_number_vs_text(env):
    layout, catalog, engine, config, snapshot, fields = env
    report = match_tables(engine, catalog, config, layout, snapshot, fields, 'meter_id',
                          ('monthly_summary', 'consumption'),
                          ('approved_meter', 'approved_meter_normalized'), '2026-11')
    assert (report.left_values, report.right_values, report.matched) == (3, 2, 1)
    assert (report.left_only, report.right_only) == (2, 1)
    assert report.right_samples == ['555']
    assert 'eşleşen 1' in report.describe()


def test_composite_facility_group_with_vkn_padding(env):
    layout, catalog, engine, config, snapshot, fields = env
    report = match_tables(engine, catalog, config, layout, snapshot, fields, 'facility_group',
                          ('monthly_summary', 'consumption'),
                          ('approved_meter', 'approved_meter_normalized'), '2026-11')
    assert report.matched == 1               # 0123456789|1 on both sides
    assert sorted(report.left_samples) == ['0123456789|2', '0999999999|1']
    assert report.right_samples == ['0123456789|3']


def test_rule_agreement_eic_vs_meter_id(env):
    layout, catalog, engine, config, *_ = env
    result = rule_agreement(engine, catalog, config, layout, 'monthly_summary', 'consumption',
                            '2026-11', ('eic', 'eic_to_meter_id'), ('meterId', 'meter_id'))
    assert (result.rows, result.both_present, result.equal, result.differ) == (3, 2, 1, 1)
    assert result.samples == [('778', '777')]


def test_missing_binding_or_period_is_explained(env):
    layout, catalog, engine, config, snapshot, fields = env
    with pytest.raises(DatasetNotFoundError, match='bağlı değil'):
        match_tables(engine, catalog, config, layout, snapshot, fields, 'eic',
                     ('monthly_summary', 'consumption'),
                     ('approved_meter', 'approved_meter_normalized'), '2026-11')
    with pytest.raises(DatasetNotFoundError):
        match_tables(engine, catalog, config, layout, snapshot, fields, 'meter_id',
                     ('monthly_summary', 'consumption'),
                     ('approved_meter', 'approved_meter_normalized'), '2020-01')
