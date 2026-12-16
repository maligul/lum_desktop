"""v0.1.46: richer dictionary entries (role, bindings, label) and bulk save."""
import json

import pytest

from lum_app.paths import RootLayout
from lum_app.storage.column_dictionary import (
    ColumnDictionaryConflict, ColumnDictionaryError, ColumnDictionaryStore,
)


@pytest.fixture
def store(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    return ColumnDictionaryStore(layout)


VKN = {'display_name': 'VKN', 'role': 'dimension', 'semantic_type': 'text',
       'default_aggregation': 'distinct_count',
       'bindings': [{'field': 'vkn', 'part': 0, 'rule': ''},
                    {'field': 'facility_group', 'part': 0, 'rule': ''}],
       'description': 'Vergi kimlik numarası'}


def test_new_properties_round_trip(store):
    store.upsert('monthly_summary', 'production', 'taxNo', VKN, expected_revision=0)
    store.upsert('monthly_summary', 'production', 'meterReadingCompany',
                 {'display_name': 'Sayaç Okuyan Kurum', 'label_for': 'reading_company'},
                 expected_revision=1)
    entries = store.read()['entries']['monthly_summary']['production']
    assert entries['taxNo']['role'] == 'dimension'
    assert entries['taxNo']['bindings'][1] == {'field': 'facility_group', 'part': 0, 'rule': ''}
    assert entries['taxNo']['description'] == 'Vergi kimlik numarası'
    assert entries['meterReadingCompany']['label_for'] == 'reading_company'


def test_canonical_field_follows_first_binding(store):
    store.upsert('monthly_summary', 'production', 'taxNo', VKN, expected_revision=0)
    entry = store.read()['entries']['monthly_summary']['production']['taxNo']
    assert entry['canonical_field'] == 'vkn'


@pytest.mark.parametrize('bindings', [
    [{'field': 'vkn', 'part': 0, 'rule': 'nonsense'}],
    [{'field': 'vkn', 'part': 5, 'rule': ''}],
    [{'field': 'Bad-Name', 'part': 0, 'rule': ''}],
    [{'field': 'vkn'}, {'field': 'vkn'}],
    'vkn',
])
def test_bindings_validation(store, bindings):
    with pytest.raises(ColumnDictionaryError):
        store.upsert('monthly_summary', 'production', 'taxNo',
                     {'display_name': 'VKN', 'bindings': bindings}, expected_revision=0)
    assert not store.path.exists()


def test_role_validation(store):
    with pytest.raises(ColumnDictionaryError):
        store.upsert('g1', 'd1', 'c', {'display_name': 'X', 'role': 'boss'}, expected_revision=0)


def test_bulk_save_one_lock_many_revisions(store):
    snapshot = store.upsert_many([
        ('monthly_summary', 'production', 'taxNo', VKN),
        ('monthly_summary', 'production', 'supply', {'display_name': 'Üretim', 'unit': 'kWh'}),
        ('monthly_summary', 'production', 'groupNo', {'display_name': 'Grup No'}),
    ], expected_revision=0)
    assert snapshot['revision'] == 3 and len(snapshot['history']) == 3
    snapshot = store.upsert_many([('monthly_summary', 'production', 'groupNo', None)],
                                 expected_revision=3)
    assert 'groupNo' not in snapshot['entries']['monthly_summary']['production']
    assert snapshot['history'][-1]['action'] == 'delete'


def test_bulk_save_conflict_writes_nothing(store):
    store.upsert('g1', 'd1', 'a', {'display_name': 'A'}, expected_revision=0)
    before = store.path.read_bytes()
    with pytest.raises(ColumnDictionaryConflict):
        store.upsert_many([('g1', 'd1', 'b', {'display_name': 'B'})], expected_revision=0)
    assert store.path.read_bytes() == before


def test_bulk_save_invalid_item_writes_nothing(store):
    with pytest.raises(ColumnDictionaryError):
        store.upsert_many([('g1', 'd1', 'a', {'display_name': 'A'}),
                           ('g1', 'd1', 'b', {'display_name': ''})], expected_revision=0)
    assert not store.path.exists()


def test_old_reader_accepts_new_entries(store):
    """v0.1.45 read() rules: schema 1, len(history) == revision, display_name str."""
    store.upsert_many([('monthly_summary', 'production', 'taxNo', VKN)], expected_revision=0)
    raw = json.loads(store.path.read_text(encoding='utf-8'))
    assert raw['schema_version'] == 1
    assert len(raw['history']) == raw['revision']
    for datasets in raw['entries'].values():
        for columns in datasets.values():
            for entry in columns.values():
                assert isinstance(entry['display_name'], str)


def test_binding_rules_match_analysis_key_rules():
    from lum_app.analysis.spec import KEY_RULES
    from lum_app.storage.column_dictionary import BINDING_RULES
    assert BINDING_RULES == set(KEY_RULES) | {''}
