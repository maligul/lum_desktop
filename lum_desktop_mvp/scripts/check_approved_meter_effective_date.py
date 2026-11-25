"""Inspect saved approved-meter effectiveDate columns without contacting EPYS."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pyarrow.parquet as pq

from lum_app.config import load_config
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import QueryEngine


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--period", required=True, help="YYYY-AA")
    args = parser.parse_args()

    config = load_config(args.config)
    catalog = RunCatalog(RootLayout(config.common_root))
    run = catalog.latest("approved_meter", args.period)
    files = catalog.files(run, "approved_meter")
    missing = [path for path in files if "effectiveDate" not in pq.read_schema(path).names]
    print("Kaynak onaylı sayaç run_id:", run.run_id)
    print("Ham Parquet sayısı:", len(files))
    print("effectiveDate sütunu olmayan Parquet sayısı:", len(missing))
    for path in missing[:5]:
        print("Sütun eksik:", path.relative_to(config.common_root))
    if len(missing) != len(files):
        engine = QueryEngine()
        source = engine.parquet_source(files)
        with engine.connect() as connection:
            total, empty = connection.execute(
                f'SELECT count(*), count(*) FILTER (WHERE "effectiveDate" IS NULL '
                f"OR TRIM(CAST(\"effectiveDate\" AS VARCHAR)) = '') FROM ({source}) AS src"
            ).fetchone()
        print("Toplam ham satır:", total)
        print("effectiveDate değeri boş/NULL olan satır:", empty)
    print("Bu komut API isteği yapmaz; kaybolan effectiveDate değerini yeniden üretemez.")


if __name__ == "__main__":
    main()
