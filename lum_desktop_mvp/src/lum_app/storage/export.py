from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import xlsxwriter

from lum_app.atomic import create_sibling_temp
from lum_app.errors import ExportTooLargeError
from lum_app.storage.query import FilterSpec, QueryEngine
from lum_app.temporal import _is_temporal_column, parse_temporal

EXCEL_DATA_ROWS_PER_SHEET = 1_048_575


def _excel_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool, datetime, date)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dict, list, tuple, set)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    else:
        value = str(value)
    if isinstance(value, str) and len(value) > 32767:
        return value[:32750] + "…[kısaltıldı]"
    return value


class ExcelExporter:
    def __init__(self, engine: QueryEngine) -> None:
        self.engine = engine

    def export(
        self,
        source_sql: str,
        filters: Iterable[FilterSpec],
        output_path: Path,
        *,
        max_rows: int | None,
        progress: Callable[[int, int], None] | None = None,
        header_labels: Mapping[str, str] | None = None,
        selected_columns: Sequence[str] | None = None,
        raw_headers: bool = False,
    ) -> int:
        filters = tuple(filters)
        if raw_headers:
            header_labels = None
        if selected_columns:
            select_sql, parameters, columns = self.engine.select_sql(
                source_sql, filters, selected_columns=selected_columns)
        else:
            select_sql, parameters, columns = self.engine.select_sql(source_sql, filters)
        temporal_columns = tuple(
            _is_temporal_column(col.name, col.data_type) for col in columns
        )
        with self.engine.connect() as connection:
            row_count = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM ({select_sql}) AS _lum_export_count", parameters
                ).fetchone()[0]
            )
            if max_rows is not None and row_count > max_rows:
                raise ExportTooLargeError(
                    f"Filtre sonucu {row_count:,} satır. İzin verilen üst sınır {max_rows:,}; "
                    "daha dar filtre uygulayın."
                )
            cursor = connection.execute(select_sql, parameters)
            descriptor, temporary = create_sibling_temp(output_path, prefix=".xl-")
            os.close(descriptor)
            workbook = None
            try:
                workbook = xlsxwriter.Workbook(
                    str(temporary), {"constant_memory": True, "strings_to_urls": False, "strings_to_formulas": False}
                )
                header_format = workbook.add_format(
                    {"bold": True, "bg_color": "#D9EAF7", "border": 1}
                )
                date_format = workbook.add_format({"num_format": "dd.mm.yyyy"})
                datetime_format = workbook.add_format(
                    {"num_format": 'dd.mm.yyyy" - "hh.mm'}
                )
                sheet_number = 0
                data_row_in_sheet = 0
                worksheet = None
                written = 0

                def open_sheet() -> Any:
                    nonlocal sheet_number, data_row_in_sheet
                    sheet_number += 1
                    data_row_in_sheet = 0
                    sheet = workbook.add_worksheet(f"Veri_{sheet_number}")
                    sheet.freeze_panes(1, 0)
                    sheet.autofilter(0, 0, 0, max(0, len(columns) - 1))
                    for column_index, column in enumerate(columns):
                        if temporal_columns[column_index]:
                            sheet.set_column(
                                column_index, column_index,
                                14 if column.data_type.upper() == "DATE" else 22,
                            )
                        sheet.write(
                            0, column_index,
                            (header_labels or {}).get(column.name) or column.name,
                            header_format,
                        )
                    return sheet

                worksheet = open_sheet()
                while True:
                    rows = cursor.fetchmany(10_000)
                    if not rows:
                        break
                    for row in rows:
                        if data_row_in_sheet >= EXCEL_DATA_ROWS_PER_SHEET:
                            worksheet = open_sheet()
                        target_row = data_row_in_sheet + 1
                        for column_index, value in enumerate(row):
                            column = columns[column_index]
                            temporal = (
                                parse_temporal(
                                    value, column_name=column.name, data_type=column.data_type
                                ) if temporal_columns[column_index] else None
                            )
                            if temporal is not None:
                                if isinstance(temporal, datetime):
                                    # Excel serial numbers cannot contain timezone info.
                                    worksheet.write_datetime(
                                        target_row, column_index,
                                        temporal.replace(tzinfo=None), datetime_format,
                                    )
                                else:
                                    worksheet.write_datetime(
                                        target_row, column_index, temporal, date_format
                                    )
                            else:
                                worksheet.write(target_row, column_index, _excel_value(value))
                        data_row_in_sheet += 1
                        written += 1
                    if progress:
                        progress(written, row_count)
                workbook.close()
                workbook = None
                os.replace(temporary, output_path)
            except Exception:
                if workbook is not None:
                    try:
                        workbook.close()
                    except Exception:
                        # Preserve the original failure rather than masking it.
                        pass
                temporary.unlink(missing_ok=True)
                raise
        return row_count
