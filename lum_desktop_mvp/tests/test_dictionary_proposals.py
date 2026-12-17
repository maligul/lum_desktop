"""v0.1.46: proposal list derived from docs/lum-veri-bilgisi.md."""
from collections import Counter

from lum_app.storage.column_dictionary import _properties
from lum_app.storage.common_fields import DEFAULT_FIELDS
from lum_app.storage.dictionary_proposals import PROPOSALS, proposal_for


def _all():
    for group, datasets in PROPOSALS.items():
        for dataset, columns in datasets.items():
            for column, properties in columns.items():
                yield group, dataset, column, properties


def test_every_proposal_passes_store_validation():
    count = 0
    for _g, _d, _c, properties in _all():
        _properties(properties)
        count += 1
    assert count > 150


def test_bindings_refer_to_default_common_fields():
    keys = {f.key for f in DEFAULT_FIELDS}
    parts = {f.key: len(f.parts) for f in DEFAULT_FIELDS}
    for _g, _d, column, properties in _all():
        for binding in properties.get('bindings', []):
            assert binding['field'] in keys, column
            assert binding['part'] < parts[binding['field']], column
        if properties.get('label_for'):
            assert properties['label_for'] in keys, column


def test_one_column_per_field_part_in_each_table():
    for group, datasets in PROPOSALS.items():
        for dataset, columns in datasets.items():
            used = Counter((b['field'], b['part']) for p in columns.values()
                           for b in p.get('bindings', []))
            assert all(n == 1 for n in used.values()), (group, dataset, used)


def test_composite_parts_complete():
    for group, datasets in PROPOSALS.items():
        for dataset, columns in datasets.items():
            bound = {(b['field'], b['part']) for p in columns.values() for b in p.get('bindings', [])}
            if ('facility_group', 0) in bound or ('facility_group', 1) in bound:
                assert {('facility_group', 0), ('facility_group', 1)} <= bound, (group, dataset)


def test_known_answers():
    losses = proposal_for('approved_meter', 'approved_meter_normalized', 'lossesSupply')
    assert losses['unit'] == 'MWh' and losses['display_name'] == 'Kayıplı Veriş (LÜM üretim)'
    assert proposal_for('monthly_summary', 'production', 'supply')['unit'] == 'kWh'
    hourly_eic = proposal_for('hourly_detail', 'consumption', 'eic')['bindings']
    assert {'field': 'meter_id', 'part': 0, 'rule': 'eic_to_meter_id'} in hourly_eic
    assert {'field': 'eic', 'part': 0, 'rule': ''} in hourly_eic
    group_no = proposal_for('monthly_summary', 'consumption', 'groupNo')['bindings']
    assert group_no == [{'field': 'facility_group', 'part': 1, 'rule': ''}]
    assert proposal_for('approved_meter', 'approved_meter_normalized', 'org_name')['role'] == 'technical'
    assert proposal_for('monthly_summary', 'tax_groups', '_lum_period')['bindings'][0]['field'] == 'period_month'
    assert proposal_for('approved_meter_hourly_other', 'meter_hourly', 'effectiveDate')['bindings'][0]['field'] == 'hour'
    assert proposal_for('approved_meter', 'approved_meter', 'organization.key')['bindings'][0]['field'] == 'retail_company'
    assert proposal_for('nope', 'nope', 'x') is None


def test_unique_id_binds_eic_with_strict_rule_and_version_is_time():
    from lum_app.storage.dictionary_proposals import proposal_for
    assert proposal_for('monthly_summary', 'production', 'uniqueId')['bindings'] == [{'field': 'eic', 'part': 0, 'rule': 'eic'}]
    assert proposal_for('approved_meter', 'input_rejects', 'uniqueId/eic')['bindings'] == [{'field': 'eic', 'part': 0, 'rule': 'eic'}]
    version = proposal_for('monthly_summary', 'production', 'version')
    assert (version['role'], version['semantic_type'], version['default_aggregation']) == (
        'time', 'period', 'none')
