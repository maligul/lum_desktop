"""v0.1.47 T1: field catalog for the analysis workspace."""
from lum_app.analysis.workspace.fields import FieldCatalog, load_columns
from lum_app.analysis.workspace.tables import TABLES, table_by_key
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage import catalog as catalog_module
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.common_fields import DEFAULT_FIELDS

PROD = ('monthly_summary', 'production')
CONS = ('monthly_summary', 'consumption')
AM = ('approved_meter', 'approved_meter')
FIELDS = {f.key: f for f in DEFAULT_FIELDS}


def _snapshot():
    return {'revision': 3, 'history': [], 'entries': {
        'monthly_summary': {
            'production': {
                'supply': {'display_name': 'Üretim', 'role': 'measure', 'unit': 'kWh',
                           'default_aggregation': 'sum', 'semantic_type': 'measure', 'bindings': []},
                '_lum_period': {'display_name': 'Dönem', 'role': 'time', 'semantic_type': 'period',
                                'bindings': [{'field': 'period_month', 'part': 0, 'rule': ''}]},
                'meterReadingCompanyId': {'display_name': 'Kurum ID', 'role': 'dimension',
                                          'bindings': [{'field': 'reading_company', 'part': 0, 'rule': ''}]},
                'meterReadingCompany': {'display_name': 'Kurum', 'role': 'dimension',
                                        'label_for': 'reading_company', 'bindings': []},
                'version': {'display_name': 'Versiyon', 'role': 'technical', 'bindings': []},
            },
            'consumption': {
                '_lum_period': {'display_name': 'Dönem', 'role': 'time',
                                'bindings': [{'field': 'period_month', 'part': 0, 'rule': ''}]},
            },
        },
    }}


COLUMNS = {
    PROD: {'supply': 'DOUBLE', '_lum_period': 'VARCHAR', 'meterReadingCompanyId': 'BIGINT',
           'meterReadingCompany': 'VARCHAR', 'version': 'VARCHAR', 'installedPower': 'DOUBLE',
           'city': 'VARCHAR', '_lum_source_id': 'VARCHAR'},
    CONS: {'_lum_period': 'VARCHAR', 'withdrawal': 'DOUBLE'},
    AM: {'_lum_period': 'VARCHAR', 'supply': 'DOUBLE'},
}


def _catalog():
    return FieldCatalog.build(_snapshot(), FIELDS, COLUMNS)


def test_tables_moved_and_lookup():
    assert table_by_key(*PROD).label == 'Ekran 1 · Aylık Üretim'
    assert len(TABLES) == 17


def test_table_field_uses_dictionary_label_role_unit():
    field = _catalog().find(PROD, 'supply')
    assert (field.label, field.role, field.unit, field.aggregation, field.data_type) == (
        'Üretim', 'measure', 'kWh', 'sum', 'DOUBLE')


def test_technical_and_label_columns_hidden_by_default():
    visible = {f.key for f in _catalog().table_fields(*PROD)}
    assert 'version' not in visible and '_lum_source_id' not in visible
    assert 'meterReadingCompany' not in visible          # shown through the common field
    assert {'supply', 'installedPower', 'city', 'meterReadingCompanyId'} <= visible
    every = {f.key for f in _catalog().table_fields(*PROD, include_hidden=True)}
    assert {'version', '_lum_source_id', 'meterReadingCompany'} <= every


def test_common_field_lists_bound_tables_only():
    catalog = _catalog()
    assert catalog.bound_tables('period_month') == [CONS, PROD]
    common = {f.key: f for f in catalog.common()}
    assert common['period_month'].table is None and common['period_month'].role == 'time'
    assert common['reading_company'].role == 'dimension'
    assert 'vkn' not in common                     # bound nowhere → not offered


def test_undefined_column_defaults():
    catalog = _catalog()
    power = catalog.find(PROD, 'installedPower')
    assert (power.label, power.role, power.aggregation) == ('installedPower', 'measure', 'sum')
    city = catalog.find(PROD, 'city')
    assert (city.role, city.aggregation) == ('dimension', 'distinct_count')
    company = catalog.find(PROD, 'meterReadingCompanyId')   # bound → dimension even if numeric
    assert (company.role, company.aggregation) == ('dimension', 'distinct_count')


def test_label_column_lookup():
    catalog = _catalog()
    assert catalog.label_column(PROD, 'reading_company') == 'meterReadingCompany'
    assert catalog.label_column(CONS, 'reading_company') is None


def test_load_columns_from_manifests(tmp_path):
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = RunStore(layout, 'monthly_summary', '2026-11')
    store.commit_batch({'production': [{'_lum_source_id': 's', 'meterId': 1, 'supply': 1.5}]},
                       [{'dataset': 'production', 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()
    columns = load_columns(RunCatalog(layout))
    assert columns[PROD]['supply'] == 'DOUBLE'
    assert CONS not in columns


def test_periods_with_data_skips_empty_runs(tmp_path):
    """21.12 diagnose: a 2027-09 run with no rows became the default period."""
    from lum_app.analysis.workspace.fields import periods_with_data
    catalog_module.reset_manifest_cache()
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = RunStore(layout, 'monthly_summary', '2026-11')
    store.commit_batch({'production': [{'_lum_source_id': 's', 'supply': 1.0}]},
                       [{'dataset': 'production', 'source_id': 's', 'status': 'success'}], batch_name='b')
    store.finish()
    empty = RunStore(layout, 'monthly_summary', '2027-09')
    empty.finish()
    assert periods_with_data(RunCatalog(layout)) == ['2026-11']
