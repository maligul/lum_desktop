from pathlib import Path
from typing import Any

from lum_app.config import AppConfig
from lum_app.etl.monthly import MonthlySummaryPipeline
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import QueryEngine


class FakeClient:
    def iter_pages(self, url, payload, *, page_size):
        yield 1, self.post_all_pages(url, payload, page_size=page_size), 1

    def post_all_pages(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        page_size: int,
        max_pages: int = 10000,
    ) -> list[dict[str, Any]]:
        if url == "tax":
            return [
                {"facilityGroupDetailId": 11, "taxNo": "111"},
                {"facilityGroupDetailId": 22, "taxNo": "222"},
            ]
        facility_id = payload["facilityGroupDetailId"]
        return [{"id": facility_id * 100, "meterId": facility_id, "value": 1.5}]


def test_monthly_pipeline_writes_all_contexts(tmp_path: Path) -> None:
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    config.auth.cas_url = "https://cas.example.test"
    config.services.all_tax_no_url = "tax"
    config.services.monthly_production_url = "prod"
    config.services.monthly_consumption_url = "cons"
    config.services.monthly_irregularity_url = "irr"
    config.etl.max_workers = 2
    config.etl.monthly_checkpoint_every = 1
    layout = RootLayout(config.common_root)
    layout.ensure()

    manifest = MonthlySummaryPipeline(config, layout, FakeClient()).run("2026-08")  # type: ignore[arg-type]
    assert manifest["status"] == "success"
    assert manifest["datasets"]["tax_groups"]["rows"] == 2
    assert manifest["datasets"]["production"]["rows"] == 2
    assert manifest["datasets"]["consumption"]["rows"] == 2
    assert manifest["datasets"]["irregularity"]["rows"] == 2

    run = RunCatalog(layout).latest("monthly_summary", "2026-08")
    source = QueryEngine.parquet_source(RunCatalog(layout).files(run, "production"))
    page = QueryEngine().page(source)
    assert page.total_rows == 2
    assert "_lum_extracted_at" in {column.name for column in page.columns}
