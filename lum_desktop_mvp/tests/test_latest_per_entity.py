"""v0.1.52.post5: hourly data deduplicated per meter, not per source id.

23.12 real data (2026-11 production): 2.081 meters had 2–4 rows per hour. The 08.12 (partial)
and 21.12 fetches brought the same meter under different source ids (Ekran 1 detail ids change
between fetches), and a few meters came twice in one fetch (two Ekran 1 rows → two detail
requests). 98 % of the duplicated values were identical, Ekran 5 had one row per hour.
"""
import duckdb

from lum_app.storage.query import QueryEngine


def _source(tmp_path, rows):
    path = tmp_path / 'h.parquet'
    values = ', '.join(
        f"('{s}', TIMESTAMP '{at}', {('NULL' if u is None else repr(u))}, TIMESTAMP '2026-11-01 {h:02d}:00', {v})"
        for s, at, u, h, v in rows)
    duckdb.sql(f"COPY (SELECT * FROM (VALUES {values}) AS t(_lum_source_id, _lum_extracted_at, uniqueId, "
               f"effectiveDate, v)) TO '{path}'")
    return f"SELECT * FROM read_parquet('{path}')"


def _values(engine, sql):
    with engine.connect() as connection:
        return sorted(connection.execute(f'SELECT uniqueId, effectiveDate, v, _lum_source_id FROM ({sql})')
                      .fetchall(), key=str)


def test_newer_fetch_with_new_source_id_replaces_older(tmp_path):
    engine = QueryEngine(threads=1)
    raw = _source(tmp_path, [('d1', '2026-12-08', 'M', 0, 1.0), ('d1', '2026-12-08', 'M', 1, 1.0),
                             ('d9', '2026-12-21', 'M', 0, 2.0), ('d9', '2026-12-21', 'M', 1, 2.0)])
    rows = _values(engine, engine.latest_per_source(raw))
    assert [(r[2], r[3]) for r in rows] == [(2.0, 'd9'), (2.0, 'd9')]


def test_two_sources_in_one_fetch_keep_one(tmp_path):
    engine = QueryEngine(threads=1)
    raw = _source(tmp_path, [('a', '2026-12-21', 'M', 0, 5.0), ('b', '2026-12-21', 'M', 0, 5.0),
                             ('a', '2026-12-21', 'M', 1, 6.0), ('b', '2026-12-21', 'M', 1, 6.0)])
    rows = _values(engine, engine.latest_per_source(raw))
    assert len(rows) == 2 and {r[3] for r in rows} == {'b'}        # deterministic: highest source id


def test_meter_missing_from_newer_fetch_keeps_older(tmp_path):
    """A partial newer fetch without this meter must not drop it."""
    engine = QueryEngine(threads=1)
    raw = _source(tmp_path, [('d1', '2026-12-08', 'OLD', 0, 1.0), ('d9', '2026-12-21', 'NEW', 0, 2.0)])
    assert {r[0] for r in _values(engine, engine.latest_per_source(raw))} == {'OLD', 'NEW'}


def test_rows_without_meter_key_use_source_dedup(tmp_path):
    engine = QueryEngine(threads=1)
    raw = _source(tmp_path, [('s', '2026-12-08', None, 0, 1.0), ('s', '2026-12-21', None, 0, 2.0),
                             ('t', '2026-12-08', None, 0, 3.0)])
    assert sorted(r[2] for r in _values(engine, engine.latest_per_source(raw))) == [2.0, 3.0]


def test_no_cte_scan_with_meter_key(tmp_path):
    engine = QueryEngine(threads=1)
    raw = _source(tmp_path, [('s', '2026-12-08', 'M', 0, 1.0)])
    with engine.connect() as connection:
        sql = engine.latest_per_source(raw)
        plan = '\n'.join(r[1] for r in connection.execute(f'EXPLAIN SELECT sum(v) FROM ({sql})').fetchall())
    assert 'CTE_SCAN' not in plan.upper()
