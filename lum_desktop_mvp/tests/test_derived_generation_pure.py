from lum_app.etl.resume_state import source_fingerprint


def test_resumed_raw_additions_change_normalization_fingerprint():
    old = [{'path':'data/approved_meter/first.parquet','rows':8}]
    updated = old + [{'path':'data/approved_meter/second.parquet','rows':3}]
    assert source_fingerprint(old) != source_fingerprint(updated)
    assert source_fingerprint(updated)==source_fingerprint(list(reversed(updated)))


def test_manifest_and_batch_representation_produce_same_raw_fingerprint():
    # Main manifest stores file paths as strings; batch manifests store dicts.
    batch_entries=[{'path':'runs/r-1/approved_meter/a.parquet','rows':1},
                   {'path':'runs/r-1/approved_meter/b.parquet','rows':5}]
    manifest_entries=[item['path'] for item in batch_entries]
    assert source_fingerprint(batch_entries) == source_fingerprint(manifest_entries)
