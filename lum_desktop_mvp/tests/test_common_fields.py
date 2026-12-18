"""v0.1.46: shared registry of common fields (conformed dimensions)."""
import pytest

from lum_app.paths import RootLayout
from lum_app.storage.common_fields import (
    DEFAULT_FIELDS, CommonField, CommonFieldConflict, CommonFieldError, CommonFieldStore,
    FieldPart,
)


@pytest.fixture
def store(tmp_path):
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    return CommonFieldStore(layout)


def test_defaults_without_file(store):
    snapshot = store.read()
    fields = store.fields(snapshot)
    assert snapshot['revision'] == 0 and not store.path.exists()
    assert set(fields) >= {'meter_id', 'eic', 'detail_id', 'vkn', 'facility_group',
                           'reading_company', 'retail_company', 'facility_type',
                           'source_type', 'period_month', 'hour'}
    assert fields['facility_group'].composite is True
    assert [p.rule for p in fields['facility_group'].parts] == ['vkn', 'text_id']
    assert fields['meter_id'].parts == (FieldPart('Sayaç', 'meter_id'),)
    assert {f.key for f in DEFAULT_FIELDS} == set(fields)


def test_upsert_and_delete_with_history(store):
    custom = CommonField('city', 'Şehir', (FieldPart('Şehir', 'text'),))
    snapshot = store.upsert(custom, expected_revision=0, actor='a')
    assert snapshot['revision'] == 1 and store.fields(snapshot)['city'].name == 'Şehir'
    assert 'meter_id' in store.fields(snapshot)            # defaults materialized
    snapshot = store.delete('city', expected_revision=1, actor='a')
    assert 'city' not in store.fields(snapshot)
    assert [h['action'] for h in snapshot['history']] == ['upsert', 'delete']
    assert store.read() == snapshot


def test_conflict(store):
    store.upsert(CommonField('city', 'Şehir', (FieldPart('Şehir', 'text'),)), expected_revision=0)
    with pytest.raises(CommonFieldConflict):
        store.upsert(CommonField('region', 'Bölge', (FieldPart('Bölge', 'text'),)),
                     expected_revision=0)


@pytest.mark.parametrize('field', [
    CommonField('Bad', 'X', (FieldPart('X', 'text'),)),
    CommonField('x', '', (FieldPart('X', 'text'),)),
    CommonField('x', 'X', ()),
    CommonField('x', 'X', tuple(FieldPart(f'P{i}', 'text') for i in range(6))),
    CommonField('x', 'X', (FieldPart('X', 'nonsense'),)),
])
def test_invalid_fields_rejected(store, field):
    with pytest.raises(CommonFieldError):
        store.upsert(field, expected_revision=0)
    assert not store.path.exists()


def test_meter_cards_setting_round_trip(tmp_path):
    from lum_app.storage.common_fields import DEFAULT_METER_CARDS, CommonFieldStore
    layout = RootLayout(tmp_path / 'root')
    layout.ensure()
    store = CommonFieldStore(layout)
    assert store.meter_cards(store.read()) == list(DEFAULT_METER_CARDS)
    snapshot = store.set_meter_cards([('monthly_summary', 'production')], expected_revision=0, actor='ali')
    assert store.meter_cards(store.read()) == [('monthly_summary', 'production')]
    assert snapshot['history'][-1]['action'] == 'meter_cards'
    with pytest.raises(CommonFieldConflict):
        store.set_meter_cards([], expected_revision=0)
