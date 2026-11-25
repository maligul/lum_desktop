from pathlib import Path

from lum_app.etl.writer import write_parquet_atomic
from lum_app.storage.export import ExcelExporter
from lum_app.storage.query import FilterSpec, QueryEngine


def test_filter_merge_and_excel_export(tmp_path: Path) -> None:
    summary_path = tmp_path / "summary.parquet"
    meter_path = tmp_path / "meter.parquet"
    write_parquet_atomic(
        summary_path,
        [
            {"meterId": 201, "company": "ABC Enerji", "production": 200.0},
            {"meterId": 202, "company": "XYZ Enerji", "production": 50.0},
        ],
        metadata={
            "_lum_period": "2026-06",
            "_lum_run_id": "s1",
            "_lum_extracted_at": "2026-07-01T10:00:00+03:00",
            "_lum_dataset": "production",
        },
    )
    write_parquet_atomic(
        meter_path,
        [
            {"meterId": 201, "version": "2026-06", "supply": 200.0, "withdrawal": 200.0},
            {"meterId": 203, "version": "2026-06", "supply": 10.0, "withdrawal": 5.0},
        ],
        metadata={
            "_lum_period": "2026-06",
            "_lum_run_id": "m1",
            "_lum_extracted_at": "2026-07-01T11:00:00+03:00",
            "_lum_dataset": "approved_meter",
        },
    )

    engine = QueryEngine()
    summary = engine.parquet_source([summary_path])
    filtered = engine.page(
        summary,
        [FilterSpec("company", "contains", "abc"), FilterSpec("production", "greater", "100")],
    )
    assert filtered.total_rows == 1
    assert filtered.rows[0][0] == 201

    merged = engine.merged_source(
        summary,
        engine.parquet_source([meter_path]),
        summary_meter_id="meterId",
        meter_meter_id="meterId",
    )
    result = engine.page(
        merged,
        [FilterSpec("summary__meterId", "equals", "201")],
    )
    names = [column.name for column in result.columns]
    assert result.total_rows == 1
    assert "meter__supply" in names
    assert result.rows[0][names.index("meter__supply")] == 200.0

    output = tmp_path / "filtered.xlsx"
    count = ExcelExporter(engine).export(
        merged,
        [FilterSpec("summary__meterId", "equals", "201")],
        output,
        max_rows=100,
    )
    assert count == 1
    assert output.read_bytes()[:2] == b"PK"


def test_fast_page_skips_exact_total_and_detects_next_page(tmp_path: Path) -> None:
    source_path = tmp_path / "rows.parquet"
    write_parquet_atomic(
        source_path,
        [{"id": 1}, {"id": 2}, {"id": 3}],
        metadata={"_lum_period": "2026-08"},
    )
    engine = QueryEngine()
    source = engine.parquet_source([source_path])

    first = engine.page(source, limit=2, exact_count=False)
    assert first.total_rows is None
    assert first.has_more is True
    assert len(first.rows) == 2

    last = engine.page(source, limit=2, offset=2, exact_count=False)
    assert last.total_rows == 3
    assert last.has_more is False
    assert len(last.rows) == 1


def test_schema_cache_survives_new_query_engine(tmp_path: Path) -> None:
    source_path = tmp_path / "schema.parquet"
    cache_dir = tmp_path / "schema-cache"
    write_parquet_atomic(
        source_path,
        [{"meterId": 201, "company": "ABC"}],
        metadata={"_lum_period": "2026-08"},
    )
    first_engine = QueryEngine(schema_cache_dir=cache_dir)
    source = first_engine.parquet_source([source_path])
    expected = first_engine.columns(source)
    source_path.unlink()

    cached = QueryEngine(schema_cache_dir=cache_dir).columns(source)
    assert cached == expected
