"""Shared dictionary snapshot, compare-and-swap, audit and undo contracts."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from lum_app.paths import RootLayout
from lum_app.storage.column_dictionary import (
    ColumnDictionaryStore, ColumnDictionaryConflict, ColumnDictionaryError,
)


def store(tmp_path):
    return ColumnDictionaryStore(RootLayout(tmp_path))


def test_revisioned_write_creates_audit_and_preserves_physical_name(tmp_path):
    db = store(tmp_path)
    assert db.read() == {'schema_version': 1, 'revision': 0, 'entries': {}, 'history': []}
    updated = db.upsert('monthly_summary', 'production', 'effectiveDate', {
        'display_name': 'Donem', 'canonical_field': 'period_month',
        'data_type': 'TIMESTAMP', 'semantic_type': 'period', 'unit': '',
        'default_aggregation': ''
    }, expected_revision=0, actor='testerA')
    assert updated['revision'] == 1
    entry = updated['entries']['monthly_summary']['production']['effectiveDate']
    assert entry['display_name'] == 'Donem'
    assert entry['canonical_field'] == 'period_month'
    assert entry['revision'] == 1
    assert updated['history'][0]['actor'] == 'testerA'
    assert updated['history'][0]['before'] is None
    assert updated['history'][0]['after'] == entry
    assert db.read() == updated


def test_stale_writer_cannot_erase_another_user_edit(tmp_path):
    db1, db2 = store(tmp_path), store(tmp_path)
    first = db1.read()['revision']
    db1.upsert('monthly_summary', 'production', 'period', {'display_name': 'A'},
               expected_revision=first, actor='user1')
    with pytest.raises(ColumnDictionaryConflict):
        db2.upsert('monthly_summary', 'production', 'meterId', {'display_name': 'B'},
                   expected_revision=first, actor='user2')
    result = db1.read()
    assert result['revision'] == 1
    assert 'meterId' not in result['entries']['monthly_summary']['production']
    assert len(result['history']) == 1


def test_two_simultaneous_writers_are_serialized(tmp_path):
    def write(name):
        try:
            store(tmp_path).upsert('approved_meter', 'approved_meter', name,
                                   {'display_name': name}, expected_revision=0)
            return 'ok'
        except ColumnDictionaryConflict:
            return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ['meterId', 'period']))
    assert sorted(results) == ['conflict', 'ok']
    assert store(tmp_path).read()['revision'] == 1


def test_corrupt_file_is_not_silently_reset(tmp_path):
    db = store(tmp_path)
    db.path.parent.mkdir(parents=True)
    db.path.write_text('{broken', encoding='utf-8')
    with pytest.raises(ColumnDictionaryError):
        db.read()
    with pytest.raises(ColumnDictionaryError):
        db.upsert('hourly_detail', 'production', 'meterId',
                  {'display_name': 'Sayac'}, expected_revision=0)
    assert db.path.read_text() == '{broken'


def test_undo_appends_new_event_and_restores_preceding_value(tmp_path):
    db = store(tmp_path)
    one = db.upsert('approved_meter', 'approved_meter', 'meterId',
                    {'display_name': 'Sayac Kimligi'}, expected_revision=0)
    two = db.upsert('approved_meter', 'approved_meter', 'meterId',
                    {'display_name': 'Olcum Kimligi'}, expected_revision=1)
    undone = db.undo(2, expected_revision=2, actor='restorer')
    current = undone['entries']['approved_meter']['approved_meter']['meterId']
    assert current['display_name'] == 'Sayac Kimligi'
    assert current['revision'] == 3
    assert undone['history'][-1]['action'] == 'undo'
    assert undone['history'][-1]['target_revision'] == 2
    assert undone['history'][-1]['actor'] == 'restorer'
    assert len(undone['history']) == 3
    assert one['revision'] == 1 and two['revision'] == 2
    with pytest.raises(ColumnDictionaryConflict):
        db.undo(1, expected_revision=3)  # newer edit for same field exists


def test_deleted_override_can_be_restored_without_rewriting_history(tmp_path):
    db = store(tmp_path)
    db.upsert('monthly_summary', 'production', 'uniqueId',
              {'display_name': 'EIC'}, expected_revision=0)
    deleted = db.delete('monthly_summary', 'production', 'uniqueId', expected_revision=1)
    assert deleted['entries'] == {}
    assert deleted['history'][-1]['after'] is None
    restored = db.undo(2, expected_revision=2)
    assert restored['entries']['monthly_summary']['production']['uniqueId']['display_name'] == 'EIC'
    assert restored['history'][-1]['revision'] == 3


def test_invalid_field_name_and_aggregation_fail_before_write(tmp_path):
    db = store(tmp_path)
    with pytest.raises(ColumnDictionaryError):
        db.upsert('monthly_summary', 'production', '../meterId',
                  {'display_name': 'bad'}, expected_revision=0)
    with pytest.raises(ColumnDictionaryError):
        db.upsert('monthly_summary', 'production', 'meterId',
                  {'display_name': 'Meter', 'default_aggregation': 'arbitrary_sql'},
                  expected_revision=0)
    assert not db.path.exists()


def test_malformed_nested_dictionary_is_rejected_before_ui_consumes_it(tmp_path):
    db = store(tmp_path)
    db.path.parent.mkdir(parents=True)
    db.path.write_text(json.dumps({
        'schema_version': 1, 'revision': 0, 'entries': {'monthly_summary': 'bad'},
        'history': [],
    }))
    with pytest.raises(ColumnDictionaryError):
        db.read()


def test_failed_atomic_write_keeps_previous_snapshot_and_releases_lock(tmp_path, monkeypatch):
    db = store(tmp_path)
    import lum_app.storage.column_dictionary as module
    original = module.atomic_write_json
    def fail(*args):
        raise OSError('synthetic network failure')
    monkeypatch.setattr(module, 'atomic_write_json', fail)
    with pytest.raises(OSError, match='synthetic network failure'):
        db.upsert('monthly_summary', 'production', 'meterId',
                  {'display_name': 'A'}, expected_revision=0)
    assert db.read()['revision'] == 0
    monkeypatch.setattr(module, 'atomic_write_json', original)
    result = db.upsert('monthly_summary', 'production', 'meterId',
                       {'display_name': 'B'}, expected_revision=0)
    assert result['revision'] == 1
