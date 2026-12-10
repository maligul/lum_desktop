from pathlib import Path
from typing import Any

import pandas as pd
from PySide6.QtWidgets import QApplication

import lum_app.etl.approved_meter as approved_meter_module
from lum_app.config import AppConfig
from lum_app.desktop.screens.approved_meter import ApprovedMeterPage
from lum_app.etl.approved_meter import (
    ApprovedMeterPipeline,
    MeterRequestTask,
    enrich_approved_meter_record,
)
from lum_app.etl.helpers import meter_id_from_eic
from lum_app.etl.meter_normalize import normalize_approved_meter_frame
from lum_app.etl.run_store import RunStore
from lum_app.paths import RootLayout
from lum_app.storage.catalog import RunCatalog
from lum_app.storage.query import QueryEngine


def test_nested_key_value_and_eic_conversion() -> None:
    assert meter_id_from_eic("40Z000116579036D") == 116579036
    assert meter_id_from_eic("ABC") is None
    row = enrich_approved_meter_record(
        {
            "organization": {"id": 5, "name": "Organizasyon"},
            "meterReadingCompany": {"id": 9, "name": "OSOS"},
            "readingType": {"key": "AUTO", "value": "Otomatik"},
            "usageType": {"key": "GEN", "value": "Üretim"},
        }
    )
    assert row["org_id"] == 5
    assert row["SAYAC OKUYAN KURUM AD"] == "OSOS"
    assert row["Okuma Tipi"] == "AUTO"
    assert row["Sayac Kullanım Tipi Key"] == "GEN"
    assert row["Sayac Kullanım Tipi"] == "Üretim"
    assert row["usageType"] == {"key": "GEN", "value": "Üretim"}


def test_full_partial_normalization() -> None:
    base = {
        "meterId": "201",
        "version": "2026-08",
        "lossesSupply": 0,
        "lossesWithdrawal": 0,
    }
    frame = pd.DataFrame(
        [
            {
                **base,
                "effectiveDateStart": "2026-08-01T00:00:00+03:00",
                "effectiveDateEnd": "2026-08-31T23:59:59+03:00",
                "supply": 30,
                "withdrawal": 15,
            },
            {
                **base,
                "effectiveDateStart": "2026-08-01T00:00:00+03:00",
                "effectiveDateEnd": "2026-08-15T23:59:59+03:00",
                "supply": 10,
                "withdrawal": 5,
            },
            {
                **base,
                "effectiveDateStart": "2026-08-16T00:00:00+03:00",
                "effectiveDateEnd": "2026-08-31T23:59:59+03:00",
                "supply": 20,
                "withdrawal": 10,
            },
        ]
    )
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, "kontrol_durumu"] == "tutarlı_full_satır_kullanıldı"
    assert result.loc[0, "supply"] == 30
    assert result.loc[0, "supply_partial_sum"] == 30


def test_no_full_rows_are_summed() -> None:
    frame = pd.DataFrame(
        [
            {
                "meterId": "301",
                "version": "2026-08",
                "effectiveDateStart": "2026-08-01T00:00:00+03:00",
                "effectiveDateEnd": "2026-08-15T23:59:59+03:00",
                "supply": 10,
                "withdrawal": 5,
                "lossesSupply": 11,
                "lossesWithdrawal": 6,
            },
            {
                "meterId": "301",
                "version": "2026-08",
                "effectiveDateStart": "2026-08-16T00:00:00+03:00",
                "effectiveDateEnd": "2026-08-31T23:59:59+03:00",
                "supply": 20,
                "withdrawal": 10,
                "lossesSupply": 21,
                "lossesWithdrawal": 11,
            },
        ]
    )
    result = normalize_approved_meter_frame(frame)
    assert len(result) == 1
    assert result.loc[0, "kontrol_durumu"] == "full_satır_yok_parçalar_toplandı"
    assert result.loc[0, "supply"] == 30
    assert result.loc[0, "lossesWithdrawal"] == 17


def test_multiple_consistent_full_rows_choose_one() -> None:
    row = {
        "meterId": "401",
        "version": "2026-08",
        "effectiveDateStart": "2026-08-01T00:00:00+03:00",
        "effectiveDateEnd": "2026-08-31T23:59:59+03:00",
        "supply": 30,
        "withdrawal": 15,
        "lossesSupply": 31,
        "lossesWithdrawal": 16,
    }
    result = normalize_approved_meter_frame(pd.DataFrame([row, row]))
    assert len(result) == 1
    assert result.loc[0, "kontrol_durumu"] == "birden_fazla_full_satır_tutarlı"


class FakeMeterClient:
    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    def post_all_pages(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        page_size: int,
        max_pages: int = 10000,
    ) -> list[dict[str, Any]]:
        self.payloads.append(payload)
        return [
            {
                "meterId": meter_id,
                "effectiveDate": payload["period"],
                "version": "2026-08",
                "effectiveDateStart": "2026-08-01T00:00:00+03:00",
                "effectiveDateEnd": "2026-08-31T23:59:59+03:00",
                "supply": 100,
                "withdrawal": 50,
                "lossesSupply": 101,
                "lossesWithdrawal": 51,
                "usageType": {"key": "GEN", "value": "Üretim"},
            }
            for meter_id in payload["meterIds"]
        ]


def test_approved_meter_does_not_save_rows_without_response_effective_date(tmp_path: Path) -> None:
    config = AppConfig()
    config.services.approved_meter_url = "fake"
    config.etl.approved_meter_request_sleep_seconds = 0
    layout = RootLayout(tmp_path / "common")
    layout.ensure()

    class MissingPeriodClient:
        def post_all_pages(self, url, payload, *, page_size):
            return [{"meterId": 123, "version": "2026-09-01T00:00:00+03:00"}]

    store = RunStore(layout, "approved_meter", "2026-06")
    pipeline = ApprovedMeterPipeline(config, layout, MissingPeriodClient())
    pipeline._fetch_tasks(store, [MeterRequestTask(1, (123,))], [], None)
    manifest = store.finish()
    assert manifest["status"] == "partial"
    assert manifest["error_count"] == 1
    assert "approved_meter" not in manifest["datasets"]


def test_approved_meter_tasks_come_from_summary(tmp_path: Path, monkeypatch, wait_for_qt) -> None:
    config = AppConfig()
    config.paths.common_root_dir = str(tmp_path / "common")
    config.auth.cas_url = "https://cas.example.test"
    config.services.approved_meter_url = "meter"
    config.etl.approved_meter_max_workers = 2
    config.etl.approved_meter_pending_factor = 4
    config.etl.approved_meter_request_sleep_seconds = 0
    config.etl.approved_meter_normalization_partitions = 2
    layout = RootLayout(config.common_root)
    layout.ensure()

    summary = RunStore(layout, "monthly_summary", "2026-08")
    summary.commit_batch(
        {
            "production": [{"meterReadingCompanyId": 7, "uniqueId": "40Z000116579036D"}],
            "consumption": [{"meterReadingCompanyId": 7, "eic": "40Z000116579037E"}],
        },
        [
            {"dataset": "production", "source_id": "p", "status": "success"},
            {"dataset": "consumption", "source_id": "c", "status": "success"},
        ],
        batch_name="summary",
    )
    summary.finish()

    observed: dict[str, int] = {}
    original = approved_meter_module.bounded_parallel_map

    def recording_map(function, items, *, max_workers, pending_factor=3, **_scheduler_extras):  # on_idle (v0.1.44)
        observed["max_workers"] = max_workers
        observed["pending_factor"] = pending_factor
        yield from original(
            function,
            items,
            max_workers=max_workers,
            pending_factor=pending_factor,
        )

    monkeypatch.setattr(approved_meter_module, "bounded_parallel_map", recording_map)
    client = FakeMeterClient()
    progress_messages: list[str] = []
    manifest = ApprovedMeterPipeline(config, layout, client).run(  # type: ignore[arg-type]
        "2026-08",
        progress=lambda _done, _total, message: progress_messages.append(message),
    )
    assert manifest["status"] == "success"
    assert client.payloads[0]["meterReadingCompany"] == 7
    assert client.payloads[0]["version"] is None
    assert client.payloads[0]["isLastVersion"] is True
    assert client.payloads[0]["meterIds"] == [116579036, 116579037]
    assert observed == {"max_workers": 2, "pending_factor": 4}
    assert any("ham veri ortak alandan bir kez okunuyor" in item for item in progress_messages)
    assert any("Sayaç normalizasyonu 2/2" in item for item in progress_messages)

    run = RunCatalog(layout).latest("approved_meter", "2026-08")
    normalized_files = RunCatalog(layout).files(run, "approved_meter_normalized")
    page = QueryEngine().page(QueryEngine.parquet_source(normalized_files))
    names = {column.name for column in page.columns}
    assert page.total_rows == 2
    assert "usageType.key" in names
    assert "Sayac Kullanım Tipi" in names

    app = QApplication.instance() or QApplication([])
    meter_page = ApprovedMeterPage(config, layout)
    wait_for_qt(lambda: not meter_page._catalog_loading)
    meter_page.schema_timer.stop()
    available = {
        meter_page.dataset_combo.itemData(index)
        for index in range(meter_page.dataset_combo.count())
    }
    assert available == {"approved_meter", "approved_meter_normalized"}
    assert meter_page.dataset_combo.currentData() == "approved_meter_normalized"
    assert "2 satır" in meter_page.dataset_combo.itemText(0)
    meter_page.close()
