from types import SimpleNamespace

from lum_app.storage.column_discovery import fields_from_manifests


def run(meta):
    return SimpleNamespace(datasets={'production': meta})


def test_combines_fields_across_versions_preferring_newest_type():
    runs = [
        run({'schema_complete': True, 'columns': [
            {'name': 'meterId', 'data_type': 'VARCHAR'},
            {'name': 'effectiveDate', 'data_type': 'TIMESTAMP'},
        ]}),
        run({'schema_complete': True, 'columns': [
            {'name': 'meterId', 'data_type': 'BIGINT'},
            {'name': 'uniqueId', 'data_type': 'VARCHAR'},
        ]}),
    ]
    assert fields_from_manifests(runs, 'production') == {
        'meterId': 'VARCHAR', 'effectiveDate': 'TIMESTAMP', 'uniqueId': 'VARCHAR',
    }


def test_malformed_incomplete_manifest_is_ignored():
    runs = [run({'schema_complete': False, 'columns': [{'name': 'bad', 'data_type': 'INTEGER'}]}),
            run({'schema_complete': True, 'columns': None}),
            run({'schema_complete': True, 'columns': [{'name': 'good'}]})]
    assert fields_from_manifests(runs, 'production') == {'good': 'VARCHAR'}
