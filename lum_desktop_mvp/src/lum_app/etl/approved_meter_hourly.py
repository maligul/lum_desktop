from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from lum_app.etl.hourly import HourlyDetailPipeline
from lum_app.errors import ApiError
from lum_app.storage.query import QueryEngine, quote_identifier
from lum_app.storage.run_use import run_read_lease


class ApprovedMeterHourlyPipeline(HourlyDetailPipeline):
    # Eski karma grup geçmişte tek/üç zamanlı sayaçları da içeriyordu.
    # Yeni katalog anahtarı bunların 5. ekrana sızmasını önler.
    GROUP = "approved_meter_hourly_other"
    VALID_DATASETS = ("meter_hourly",)
    SERVICE_URL_FIELD = "approved_meter_hourly_url"
    PHASE_ONLY = False
    PHASE_TYPES = frozenset({"SINGLE_PHASE", "THREE_PHASE"})

    def _write_queue_size(self) -> int:
        return max(1, self.config.etl.approved_meter_hourly_write_queue_size)

    def _pending_factor(self) -> int:
        return max(1, self.config.etl.approved_meter_hourly_pending_factor)

    def run(self, period, **kwargs):
        kwargs.setdefault("datasets", self.VALID_DATASETS)
        return super().run(period, **kwargs)

    def _source_ids(self, period, dataset):
        # Raw source preserves versions and partial rows before normalization.
        source_id = getattr(self, '_pinned_run_ids', {}).get(dataset)
        run = (self.catalog.get(source_id) if source_id
               else self.catalog.latest('approved_meter', period))
        if run.group != 'approved_meter' or run.period != period or run.status not in {'success','partial'}:
            raise ValueError('Sabitlenen onayli sayac kaynagi uygun degil')
        self.source_run_id = run.run_id
        with run_read_lease(self.layout, (run.run_id,)):
            files = self.catalog.files(run, "approved_meter")
            engine = QueryEngine()
            source = engine.parquet_source(files)
            columns = {c.name for c in engine.columns(source)}
            required = {"effectiveDate", "version", "meterId"}
            if not required <= columns:
                raise ValueError(
                    "Ham onaylı sayaç Parquet kaynağında effectiveDate, version ve meterId "
                    "zorunludur. Saatlik isteğin period alanı satırdaki effectiveDate "
                    "değerinden oluşturulur; çekim ayı kullanılmaz."
                )
            reading_columns = [name for name in ("readingType.key", "Okuma Tipi") if name in columns]
            if not reading_columns:
                raise ValueError(
                    "Ham onaylı sayaç verisinde readingType.key / Okuma Tipi sütunu yok. "
                    "Tek/üç zamanlı sayaçları güvenle ayırmak için kaynak çekimi kontrol edin."
                )
            reading_parts = [
                f"NULLIF(TRIM(CAST({quote_identifier(name)} AS VARCHAR)), '')"
                for name in reading_columns
            ]
            reading_expression = (
                reading_parts[0] if len(reading_parts) == 1
                else "COALESCE(" + ", ".join(reading_parts) + ")"
            )
            with engine.connect() as connection:
                records = connection.execute(
                    f'SELECT DISTINCT "effectiveDate", "version", "meterId", {reading_expression} '
                    f'FROM ({source}) AS src'
                ).fetchall()
        routes: dict[str, bool] = {}
        for effective_date, version, meter, reading_type in records:
            if version is None or meter is None:
                raise ValueError("Versiyon/sayaç ID boş; yanlış istek göndermemek için durduruldu.")
            p = str(effective_date).strip() if effective_date is not None else ""
            if not p:
                raise ValueError(
                    f"Ham onaylı sayaç satırında effectiveDate boş: meterId={meter}, "
                    f"version={version}, kaynak_run_id={run.run_id}."
                )
            version = str(version).strip()
            if not p or not version:
                raise ValueError("Dönem veya versiyon boş.")
            try:
                number = Decimal(str(meter))
                if not number.is_finite() or number != number.to_integral_value():
                    raise ValueError("Sayaç ID tam sayı olmalı.")
                meter_id = int(number)
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"Geçersiz sayaç ID: {meter}") from exc
            key = json.dumps([p, version, meter_id], ensure_ascii=False, separators=(",", ":"))
            phase = str(reading_type or "").strip().upper() in self.PHASE_TYPES
            if key in routes and routes[key] != phase:
                raise ValueError(
                    f"Aynı period/version/meterId için çelişen okuma tipleri var: {key}. "
                    "Yanlış servise istek atmamak için çekim durduruldu."
                )
            routes[key] = phase
        return sorted(key for key, phase in routes.items() if phase == self.PHASE_ONLY)

    def request_payload(self, source_id):
        period, version, meter_id = json.loads(source_id)
        size = self.config.etl.approved_meter_hourly_page_size
        return {"period": period, "version": version, "meterId": meter_id,
                "page": {"number": 1, "size": size}}

    def _fetch_rows(self, dataset, source_id):
        payload = self.request_payload(source_id)
        period, version, meter_id = payload["period"], payload["version"], payload["meterId"]
        size = payload["page"]["size"]
        rows = []
        try:
            for _, items, _ in self.client.iter_pages(
                getattr(self.config.services, self.SERVICE_URL_FIELD),
                payload, page_size=size, method="POST",
            ):
                for item in items:
                    item.update({"_lum_request_period": period, "_lum_request_version": version,
                                 "_lum_request_meter_id": meter_id,
                                 "_lum_source_approved_run_id": self.source_run_id})
                rows.extend(items)
        except ApiError as exc:
            raise ApiError(
                f"Kaynak onaylı sayaç üçlüsü: meterId={meter_id}, period={period}, "
                f"version={version}, kaynak_run_id={self.source_run_id}; {exc}"
            ) from exc
        return rows


class ApprovedMeterPhaseHourlyPipeline(ApprovedMeterHourlyPipeline):
    """SINGLE_PHASE ve THREE_PHASE için ayrı servis ve ayrı veri kataloğu."""

    GROUP = "approved_meter_phase_hourly"
    SERVICE_URL_FIELD = "approved_meter_phase_hourly_url"
    PHASE_ONLY = True
