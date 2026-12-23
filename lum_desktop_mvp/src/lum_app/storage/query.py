from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from lum_app.atomic import atomic_write_json
from lum_app.errors import ConfigurationError, DatasetNotFoundError, QueryCancelledError
from lum_app.storage.summary_meter import build_summary_meter_projection
from lum_app.storage.filter_localization import localized_filter_sql


@dataclass(frozen=True, slots=True)
class ColumnInfo:
    name: str
    data_type: str


@dataclass(frozen=True, slots=True)
class FilterSpec:
    column: str
    operator: str
    value: Any = None
    second_value: Any = None


@dataclass(frozen=True, slots=True)
class PageResult:
    columns: tuple[ColumnInfo, ...]
    rows: tuple[tuple[Any, ...], ...]
    total_rows: int | None
    limit: int
    offset: int
    has_more: bool


OPERATORS = {
    "contains",
    "equals",
    "not_equals",
    "greater",
    "greater_equal",
    "less",
    "less_equal",
    "between",
    "in",
    "is_null",
    "not_null",
}


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def merge_exact_predicate(
    summary_meter_id: str,
    meter_meter_id: str,
    *,
    summary_alias: str = "s",
    meter_alias: str = "m",
) -> str:
    """Share the *unchanged* text/period equality from the third screen's LEFT JOIN."""
    # Aliases are static application-generated identifiers (never user-supplied SQL).
    return (
        f"CAST({summary_alias}.{quote_identifier(summary_meter_id)} AS VARCHAR) "
        f"= CAST({meter_alias}.{quote_identifier(meter_meter_id)} AS VARCHAR) "
        f"AND CAST({summary_alias}._lum_period AS VARCHAR) "
        f"= CAST({meter_alias}._lum_period AS VARCHAR)"
    )


class QueryCancel:
    """Thread-safe handle: the GUI may interrupt a worker's DuckDB query (v0.1.36)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connection = None
        self.cancelled = False

    def attach(self, connection) -> None:
        with self._lock:
            if self.cancelled:
                raise QueryCancelledError('Sorgu iptal edildi')
            self._connection = connection

    def detach(self) -> None:
        with self._lock:
            self._connection = None

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            connection = self._connection
        if connection is not None:
            try:
                connection.interrupt()
            except Exception:
                pass


class QueryEngine:
    def __init__(self, threads: int = 4, schema_cache_dir: Path | None = None) -> None:
        self.threads = max(1, threads)
        self.schema_cache_dir = Path(schema_cache_dir) if schema_cache_dir else None
        self._columns_cache: dict[str, tuple[ColumnInfo, ...]] = {}
        self._cache_lock = threading.RLock()

    def connect(self) -> duckdb.DuckDBPyConnection:
        connection = duckdb.connect(database=":memory:")
        connection.execute(f"SET threads = {self.threads}")
        connection.execute("SET preserve_insertion_order = false")
        return connection

    @staticmethod
    def parquet_source(files: Sequence[Path]) -> str:
        # Dosya listesi tamamlanmış run manifestlerinden gelir. Ağ paylaşımında her
        # dosyaya ikinci kez is_file() yapmak yüzlerce gereksiz SMB çağrısı üretir;
        # eksik dosya varsa DuckDB sorgusu zaten açık bir hata döndürür.
        paths = [Path(path) for path in files]
        if not paths:
            raise DatasetNotFoundError("Sorgulanacak Parquet dosyası bulunamadı.")
        literals = ", ".join(_quote_literal(str(path)) for path in paths)
        source_sql = (
            f"SELECT * FROM read_parquet([{literals}], "
            "union_by_name = true, hive_partitioning = false)"
        )
        return source_sql

    def parquet_source_with_columns(
        self,
        files: Sequence[Path],
        columns_hint: Sequence[ColumnInfo] | None,
    ) -> str:
        source_sql = self.parquet_source(files)
        if columns_hint:
            self.register_columns(source_sql, columns_hint)
        return source_sql

    def _schema_cache_path(self, source_sql: str) -> Path | None:
        if self.schema_cache_dir is None:
            return None
        digest = hashlib.sha256(source_sql.encode("utf-8")).hexdigest()
        return self.schema_cache_dir / f"{digest}.json"

    def register_columns(
        self,
        source_sql: str,
        columns: Sequence[ColumnInfo],
    ) -> tuple[ColumnInfo, ...]:
        normalized = tuple(ColumnInfo(str(item.name), str(item.data_type)) for item in columns)
        with self._cache_lock:
            self._columns_cache[source_sql] = normalized
        cache_path = self._schema_cache_path(source_sql)
        if cache_path is not None:
            try:
                atomic_write_json(
                    cache_path,
                    {
                        "columns": [
                            {"name": item.name, "data_type": item.data_type}
                            for item in normalized
                        ]
                    },
                )
            except OSError:
                # Önbellek yalnız hızlandırma amaçlıdır; yazılamaması sorguyu engellemez.
                pass
        return normalized

    def columns(self, source_sql: str) -> tuple[ColumnInfo, ...]:
        with self._cache_lock:
            cached = self._columns_cache.get(source_sql)
        if cached is not None:
            return cached

        cache_path = self._schema_cache_path(source_sql)
        if cache_path is not None and cache_path.is_file():
            try:
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
                raw = payload["columns"]
                cached = tuple(
                    ColumnInfo(str(item["name"]), str(item["data_type"])) for item in raw
                )
                if cached:
                    with self._cache_lock:
                        self._columns_cache[source_sql] = cached
                    return cached
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                pass

        with self.connect() as connection:
            rows = connection.execute(
                f"DESCRIBE SELECT * FROM ({source_sql}) AS _lum_source"
            ).fetchall()
        discovered = tuple(ColumnInfo(name=str(row[0]), data_type=str(row[1])) for row in rows)
        return self.register_columns(source_sql, discovered)

    @staticmethod
    def _cast_parameter_placeholder(data_type: str) -> str:
        normalized = data_type.upper()
        if any(
            marker in normalized
            for marker in (
                "INT",
                "DECIMAL",
                "NUMERIC",
                "DOUBLE",
                "FLOAT",
                "REAL",
                "DATE",
                "TIME",
                "BOOLEAN",
            )
        ):
            return f"TRY_CAST(? AS {data_type})"
        return "?"

    def build_where(
        self,
        filters: Iterable[FilterSpec],
        columns: Sequence[ColumnInfo],
    ) -> tuple[str, list[Any]]:
        types = {column.name: column.data_type for column in columns}
        clauses: list[str] = []
        parameters: list[Any] = []
        for item in filters:
            if item.column not in types:
                raise ConfigurationError(f"Filtre sütunu veri setinde yok: {item.column}")
            if item.operator not in OPERATORS:
                raise ConfigurationError(f"Desteklenmeyen filtre işlemi: {item.operator}")
            identifier = quote_identifier(item.column)
            localized = localized_filter_sql(
                identifier, types[item.column], item.operator, item.value, item.second_value
            )
            if localized is not None:
                clause, bound = localized
                clauses.append(clause)
                parameters.extend(bound)
                continue
            placeholder = self._cast_parameter_placeholder(types[item.column])
            if item.operator == "contains":
                clauses.append(f"CAST({identifier} AS VARCHAR) ILIKE ?")
                parameters.append(f"%{item.value}%")
            elif item.operator == "equals":
                clauses.append(f"{identifier} = {placeholder}")
                parameters.append(item.value)
            elif item.operator == "not_equals":
                clauses.append(f"{identifier} <> {placeholder}")
                parameters.append(item.value)
            elif item.operator == "greater":
                clauses.append(f"{identifier} > {placeholder}")
                parameters.append(item.value)
            elif item.operator == "greater_equal":
                clauses.append(f"{identifier} >= {placeholder}")
                parameters.append(item.value)
            elif item.operator == "less":
                clauses.append(f"{identifier} < {placeholder}")
                parameters.append(item.value)
            elif item.operator == "less_equal":
                clauses.append(f"{identifier} <= {placeholder}")
                parameters.append(item.value)
            elif item.operator == "between":
                clauses.append(f"{identifier} BETWEEN {placeholder} AND {placeholder}")
                parameters.extend((item.value, item.second_value))
            elif item.operator == "in":
                values = item.value
                if isinstance(values, str):
                    values = [value.strip() for value in values.split(",") if value.strip()]
                values = list(values or [])
                if not values:
                    clauses.append("FALSE")
                else:
                    marks = ", ".join(placeholder for _ in values)
                    clauses.append(f"{identifier} IN ({marks})")
                    parameters.extend(values)
            elif item.operator == "is_null":
                clauses.append(f"{identifier} IS NULL")
            elif item.operator == "not_null":
                clauses.append(f"{identifier} IS NOT NULL")
        return (" WHERE " + " AND ".join(clauses) if clauses else "", parameters)

    def select_sql(
        self,
        source_sql: str,
        filters: Iterable[FilterSpec],
        *,
        selected_columns: Sequence[str] | None = None,
        order_by: str | None = None,
        descending: bool = False,
    ) -> tuple[str, list[Any], tuple[ColumnInfo, ...]]:
        available = self.columns(source_sql)
        available_names = {column.name for column in available}
        if selected_columns:
            unknown = set(selected_columns) - available_names
            if unknown:
                raise ConfigurationError(f"Bilinmeyen sütunlar: {', '.join(sorted(unknown))}")
            selected_columns = tuple(dict.fromkeys(selected_columns))
            projection = ", ".join(quote_identifier(name) for name in selected_columns)
            # v0.1.41: column info must follow the projection order, or the
            # table header and the data would be paired wrongly on reorder.
            by_name = {column.name: column for column in available}
            selected_info = tuple(by_name[name] for name in selected_columns)
        else:
            projection = "*"
            selected_info = available
        where_sql, parameters = self.build_where(filters, available)
        sql = f"SELECT {projection} FROM ({source_sql}) AS _lum_source{where_sql}"
        if order_by:
            if order_by not in available_names:
                raise ConfigurationError(f"Sıralama sütunu veri setinde yok: {order_by}")
            sql += f" ORDER BY {quote_identifier(order_by)} {'DESC' if descending else 'ASC'}"
        return sql, parameters, selected_info

    def page(
        self,
        source_sql: str,
        filters: Iterable[FilterSpec] = (),
        *,
        limit: int = 500,
        offset: int = 0,
        order_by: str | None = None,
        descending: bool = False,
        exact_count: bool = True,
        selected_columns: Sequence[str] | None = None,
    ) -> PageResult:
        select_sql, parameters, columns = self.select_sql(
            source_sql,
            filters,
            selected_columns=selected_columns,
            order_by=order_by,
            descending=descending,
        )
        with self.connect() as connection:
            if exact_count:
                total: int | None = int(
                    connection.execute(
                        f"SELECT COUNT(*) FROM ({select_sql}) AS _lum_count", parameters
                    ).fetchone()[0]
                )
                rows = connection.execute(
                    f"{select_sql} LIMIT ? OFFSET ?", [*parameters, int(limit), int(offset)]
                ).fetchall()
                has_more = offset + len(rows) < total
            else:
                # Normal tablo gezintisinde tüm veri setini COUNT(*) ile taramak yerine
                # yalnız bir fazla satır isteriz. Fazla satır sonraki sayfa olduğunu söyler.
                fetched = connection.execute(
                    f"{select_sql} LIMIT ? OFFSET ?",
                    [*parameters, int(limit) + 1, int(offset)],
                ).fetchall()
                has_more = len(fetched) > limit
                rows = fetched[:limit]
                total = None if has_more else offset + len(rows)
        return PageResult(
            columns=columns,
            rows=tuple(tuple(value for value in row) for row in rows),
            total_rows=total,
            limit=limit,
            offset=offset,
            has_more=has_more,
        )

    def distinct_values(
        self,
        source_sql: str,
        column: str,
        *,
        search: str = "",
        limit: int = 100,
        cancel: QueryCancel | None = None,
    ) -> tuple[Any, ...]:
        """On-demand, bounded suggestions from a trusted current data source.

        This query intentionally runs only when a user presses the UI button.
        A full scan may still be required to find distinct values. No preloading
        on startup and no unbounded list of meter/source IDs in application RAM.
        """
        if cancel is not None and cancel.cancelled:
            raise QueryCancelledError('Sorgu iptal edildi')
        known_types = {item.name: item.data_type for item in self.columns(source_sql)}
        if column not in known_types:
            raise ConfigurationError(f"Bilinmeyen filtre sütunu: {column}")
        identifier = quote_identifier(column)
        count = max(1, min(int(limit), 100))
        where = f"{identifier} IS NOT NULL"
        params: list[Any] = []
        if search.strip():
            localized = localized_filter_sql(
                identifier, known_types[column], "contains", search.strip()
            )
            if localized is not None:
                expression, values = localized
                where += f" AND {expression}"
                params.extend(values)
            else:
                where += f" AND CAST({identifier} AS VARCHAR) ILIKE ?"
                params.append(f"%{search.strip()}%")
        sql = (
            f"SELECT DISTINCT {identifier} FROM ({source_sql}) AS _lum_suggestion "
            f"WHERE {where} ORDER BY CAST({identifier} AS VARCHAR) LIMIT ?"
        )
        with self.connect() as connection:
            if cancel is None:
                rows = connection.execute(sql, [*params, count]).fetchall()
            else:
                cancel.attach(connection)
                try:
                    rows = connection.execute(sql, [*params, count]).fetchall()
                except Exception as exc:
                    if cancel.cancelled:
                        raise QueryCancelledError('Sorgu iptal edildi') from exc
                    raise
                finally:
                    cancel.detach()
                if cancel.cancelled:
                    raise QueryCancelledError('Sorgu iptal edildi')
        return tuple(row[0] for row in rows)

    # 23.12 real data: the same meter came under different source ids (Ekran 1 detail ids change
    # between fetches; a meter with two Ekran 1 rows is requested twice) → 2–4 rows per hour.
    # Hourly data is therefore deduplicated per meter: the newest fetch, and in it one source id.
    ENTITY_COLUMNS = ("uniqueId", "eic", "meterEic", "meterId")

    def latest_per_source(self, raw_source_sql: str) -> str:
        columns = self.columns(raw_source_sql)
        names = {column.name for column in columns}
        required = {"_lum_source_id", "_lum_extracted_at"}
        if not required.issubset(names):
            missing = ", ".join(sorted(required - names))
            raise ConfigurationError(f"Güncel görünüm için eksik teknik sütun: {missing}")
        entity_columns = [name for name in self.ENTITY_COLUMNS if name in names]
        if not entity_columns:
            latest_sql = f"""
            WITH _raw AS NOT MATERIALIZED ({raw_source_sql}),
            _latest AS (
                SELECT _lum_source_id, MAX(_lum_extracted_at) AS _lum_latest_at
                FROM _raw
                GROUP BY _lum_source_id
            )
            SELECT _raw.*
            FROM _raw
            INNER JOIN _latest
              ON _raw._lum_source_id = _latest._lum_source_id
             AND _raw._lum_extracted_at = _latest._lum_latest_at
        """
            self.register_columns(latest_sql, columns)
            return latest_sql
        entity = "coalesce(" + ", ".join(
            f"NULLIF(trim(CAST({quote_identifier(name)} AS VARCHAR)), '')" for name in entity_columns) + ")"
        latest_sql = f"""
            WITH _raw AS NOT MATERIALIZED ({raw_source_sql}),
            _keyed AS NOT MATERIALIZED (SELECT *, {entity} AS _lum_entity FROM _raw),
            _latest AS (
                SELECT _lum_entity,
                       MAX({{'at': _lum_extracted_at, 'source': _lum_source_id}}) AS _lum_pick
                FROM _keyed
                WHERE _lum_entity IS NOT NULL
                GROUP BY _lum_entity
            ),
            _latest_source AS (
                SELECT _lum_source_id, MAX(_lum_extracted_at) AS _lum_latest_at
                FROM _keyed
                WHERE _lum_entity IS NULL
                GROUP BY _lum_source_id
            )
            SELECT _keyed.* EXCLUDE (_lum_entity)
            FROM _keyed
            INNER JOIN _latest
              ON _keyed._lum_entity = _latest._lum_entity
             AND _keyed._lum_extracted_at = _latest._lum_pick['at']
             AND _keyed._lum_source_id = _latest._lum_pick['source']
            UNION ALL
            SELECT _keyed.* EXCLUDE (_lum_entity)
            FROM _keyed
            INNER JOIN _latest_source
              ON _keyed._lum_source_id = _latest_source._lum_source_id
             AND _keyed._lum_extracted_at = _latest_source._lum_latest_at
            WHERE _keyed._lum_entity IS NULL
        """
        self.register_columns(latest_sql, columns)
        return latest_sql

    def summary_with_meter_fallback(
        self,
        source_sql: str,
        *,
        meter_column: str,
        eic_columns: Sequence[str],
    ) -> str:
        """Expose EIC-derived meter IDs without rewriting historical Parquet.

        The displayed ``summary__meterId`` and the join will use the same
        value. Nonempty source meter IDs retain their original text value.
        """
        columns = self.columns(source_sql)
        projected = build_summary_meter_projection(
            source_sql, tuple(item.name for item in columns),
            meter_column=meter_column, eic_columns=eic_columns,
        )
        if projected != source_sql:
            output_columns = [
                ColumnInfo(item.name, 'VARCHAR' if item.name == meter_column else item.data_type)
                for item in columns
            ]
            if meter_column not in {item.name for item in columns}:
                output_columns.append(ColumnInfo(meter_column, 'VARCHAR'))
            self.register_columns(projected, output_columns)
        return projected

    def merged_source(
        self,
        summary_sql: str,
        meter_sql: str,
        *,
        summary_meter_id: str,
        meter_meter_id: str,
    ) -> str:
        summary_columns = self.columns(summary_sql)
        meter_columns = self.columns(meter_sql)
        summary_names = {column.name for column in summary_columns}
        meter_names = {column.name for column in meter_columns}
        missing: list[str] = []
        if summary_meter_id not in summary_names:
            missing.append(f"özet.{summary_meter_id}")
        if meter_meter_id not in meter_names:
            missing.append(f"sayaç.{meter_meter_id}")
        if "_lum_period" not in summary_names:
            missing.append("özet._lum_period")
        if "_lum_period" not in meter_names:
            missing.append("sayaç._lum_period")
        if missing:
            raise ConfigurationError(
                "Merge anahtarları bulunamadı: "
                + ", ".join(missing)
                + ". config.toml [columns] alanlarını kontrol edin."
            )
        projection: list[str] = []
        projection.extend(
            f"s.{quote_identifier(column.name)} AS {quote_identifier('summary__' + column.name)}"
            for column in summary_columns
        )
        projection.extend(
            f"m.{quote_identifier(column.name)} AS {quote_identifier('meter__' + column.name)}"
            for column in meter_columns
        )
        merged_sql = f"""
            SELECT {", ".join(projection)}
            FROM ({summary_sql}) AS s
            LEFT JOIN ({meter_sql}) AS m
              ON {merge_exact_predicate(summary_meter_id, meter_meter_id)}
        """
        self.register_columns(
            merged_sql,
            [
                *(ColumnInfo(f"summary__{item.name}", item.data_type) for item in summary_columns),
                *(ColumnInfo(f"meter__{item.name}", item.data_type) for item in meter_columns),
            ],
        )
        return merged_sql
