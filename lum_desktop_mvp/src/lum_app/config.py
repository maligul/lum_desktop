from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lum_app.errors import ConfigurationError


@dataclass(slots=True)
class PathsConfig:
    common_root_dir: str = r"\\sirket_ortak\lum_birimi\LUM"
    local_cache_dir: str = ""


@dataclass(slots=True)
class AuthConfig:
    cas_url: str = ""
    ticket_path: str = "/v1/tickets"
    tgt_timeout_seconds: int = 60
    username_env: str = "EPYS_USERNAME"
    password_env: str = "EPYS_PASSWORD"
    token_valid_minutes: int = 45
    token_refresh_minutes: int = 40


@dataclass(slots=True)
class HttpConfig:
    verify_ssl: bool = True
    ca_bundle: str = ""
    # Standart (certifi) listeye EKLENECEK kurumsal/VPN kök sertifikaları.
    # .cer/.crt/.pem; PEM veya DER olabilir. Göreli yollar config.toml klasörüne göredir.
    extra_ca_certs: list[str] = field(default_factory=list)
    # false: Python 3.13+ katı X.509 kontrolünü kapatır ("Missing Authority Key
    # Identifier" hatası için). Sertifika doğrulaması yine yapılır.
    x509_strict: bool = True
    connect_timeout_seconds: int = 15
    read_timeout_seconds: int = 180
    max_attempts: int = 5
    backoff_factor: float = 1.0
    pool_connections: int = 20
    pool_maxsize: int = 20
    # v0.1.44: bound silent waits. A server "Retry-After" is obeyed only up to
    # this many seconds (urllib3 default would sleep up to 6 hours) and a read
    # timeout is retried fewer times than 429/5xx answers.
    retry_after_max_seconds: int = 60
    read_attempts: int = 2

    def worst_case_request_seconds(self) -> int:
        """Longest one request may wait without an error (one TGT attempt)."""
        attempts = max(1, self.max_attempts)
        return (attempts * (self.connect_timeout_seconds + self.read_timeout_seconds)
                + (attempts - 1) * self.retry_after_max_seconds)

    @property
    def verify_value(self) -> bool | str:
        return self.ca_bundle or self.verify_ssl


@dataclass(slots=True)
class ServicesConfig:
    approved_meter_hourly_url: str = ""
    approved_meter_phase_hourly_url: str = ""
    all_tax_no_url: str = ""
    monthly_production_url: str = ""
    monthly_consumption_url: str = ""
    monthly_irregularity_url: str = ""
    approved_meter_url: str = ""
    hourly_production_url: str = ""
    hourly_consumption_url: str = ""
    hourly_irregularity_url: str = ""
    hourly_irregularity_enabled: bool = False
    hourly_production_id_parameter: str = "id"
    hourly_consumption_id_parameter: str = "id"
    hourly_irregularity_id_parameter: str = "id"
    approved_meter_ids_parameter: str = "meterIds"

    def hourly_url_for(self, dataset: str) -> str:
        try:
            return {
                "production": self.hourly_production_url,
                "consumption": self.hourly_consumption_url,
                "irregularity": self.hourly_irregularity_url,
            }[dataset]
        except KeyError as exc:
            raise ConfigurationError(f"Bilinmeyen saatlik veri türü: {dataset}") from exc

    def hourly_parameter_for(self, dataset: str) -> str:
        try:
            return {
                "production": self.hourly_production_id_parameter,
                "consumption": self.hourly_consumption_id_parameter,
                "irregularity": self.hourly_irregularity_id_parameter,
            }[dataset]
        except KeyError as exc:
            raise ConfigurationError(f"Bilinmeyen saatlik veri türü: {dataset}") from exc


@dataclass(slots=True)
class ColumnsConfig:
    facility_group_detail_id: str = "facilityGroupDetailId"
    meter_reading_company_id: str = "meterReadingCompanyId"
    production_eic: str = "uniqueId"
    consumption_eic: str = "eic"
    summary_meter_id: str = "meterId"
    approved_meter_id: str = "meterId"
    production_detail_id: str = "id"
    consumption_detail_id: str = "id"
    irregularity_detail_id: str = "id"

    def detail_id_for(self, dataset: str) -> str:
        mapping = {
            "production": self.production_detail_id,
            "consumption": self.consumption_detail_id,
            "irregularity": self.irregularity_detail_id,
        }
        try:
            return mapping[dataset]
        except KeyError as exc:
            raise ConfigurationError(f"Bilinmeyen detay veri türü: {dataset}") from exc


@dataclass(slots=True)
class EtlConfig:
    max_workers: int = 10
    approved_meter_max_workers: int = 15
    approved_meter_pending_factor: int = 10
    hourly_max_workers: int = 15
    hourly_pending_factor: int = 10
    hourly_write_queue_size: int = 2
    approved_meter_hourly_write_queue_size: int = 1
    approved_meter_hourly_pending_factor: int = 3
    hourly_local_staging: bool = True
    hourly_staging_dir: str = ""
    monthly_checkpoint_every: int = 2_000
    hourly_checkpoint_every: int = 250
    approved_meter_checkpoint_every: int = 100
    tax_groups_page_size: int = 1000
    approved_meter_hourly_page_size: int = 800
    monthly_page_size: int = 100000
    facility_page_size: int = 10000
    hourly_page_size: int = 2000
    approved_meter_page_size: int = 10000
    approved_meter_batch_size: int = 10
    approved_meter_request_sleep_seconds: float = 0.08
    approved_meter_normalization_partitions: int = 32
    lock_stale_hours: int = 12
    # v0.1.45: screen 4 is bound by EPYS latency per request. When this is
    # above hourly_max_workers, parallelism starts at hourly_max_workers and is
    # raised up to this ceiling while it increases throughput (0 = off).
    hourly_adaptive_max_workers: int = 30
    # v0.1.45: EPYS consumption-hourly answers in ~1 s but sometimes stalls
    # for minutes (205 s measured). A request slower than this is not waited
    # for; the ID is retried once at the end of the run with the normal
    # [http] read timeout (0 = off).
    hourly_read_timeout_seconds: int = 30
    # EPYS answers that mean "no data for this ID" (IDs change when EPYS
    # recalculates). Stored as status not_found / error_kind 'veri_yok' and
    # not counted as errors. Only when EVERY errorCode of the answer is listed.
    not_found_error_codes: list[str] = field(
        default_factory=lambda: ["(VAL)LUY-154", "(VAL)LUY-389"])


HOURLY_PAGE_SIZE_RANGE = (1_000, 10_000)


@dataclass(slots=True)
class DesktopConfig:
    page_size: int = 500
    query_threads: int = 8
    hourly_excel_export_limit: int = 1_000_000
    default_excel_export_limit: int = 5_000_000


@dataclass(slots=True)
class AppConfig:
    paths: PathsConfig = field(default_factory=PathsConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    http: HttpConfig = field(default_factory=HttpConfig)
    services: ServicesConfig = field(default_factory=ServicesConfig)
    columns: ColumnsConfig = field(default_factory=ColumnsConfig)
    etl: EtlConfig = field(default_factory=EtlConfig)
    desktop: DesktopConfig = field(default_factory=DesktopConfig)
    config_path: Path | None = None

    @property
    def common_root(self) -> Path:
        raw = os.environ.get("LUM_COMMON_ROOT_DIR", self.paths.common_root_dir)
        return Path(os.path.expandvars(os.path.expanduser(raw)))

    @property
    def local_cache(self) -> Path:
        raw = self.paths.local_cache_dir
        if raw:
            return Path(os.path.expandvars(os.path.expanduser(raw)))
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
        return Path(base) / "LUMDesktop" / "cache"

    def require_urls(self, *field_names: str) -> None:
        missing = [name for name in field_names if not getattr(self.services, name, "").strip()]
        if not self.auth.cas_url.strip():
            missing.insert(0, "auth.cas_url")
        if missing:
            raise ConfigurationError(
                "config.toml içinde şu adresler doldurulmalı: " + ", ".join(missing)
            )


def _application_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def config_candidates() -> list[Path]:
    candidates: list[Path] = []
    explicit = os.environ.get("LUM_CONFIG_FILE")
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(_application_dir() / "config.toml")
    candidates.append(Path.cwd() / "config.toml")
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "LUMDesktop" / "config.toml")
    # Sıra korunurken tekrarları kaldır.
    return list(dict.fromkeys(candidates))


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigurationError(f"config.toml [{name}] bölümü tablo olmalı.")
    return value


def _resolve_config_relative(raw: str, base_dir: Path) -> Path:
    candidate = Path(os.path.expandvars(os.path.expanduser(raw)))
    return candidate if candidate.is_absolute() else (base_dir / candidate)


def _read_cert_as_pem(path: Path) -> str:
    """PEM veya DER (Windows'tan dışa aktarılan .cer) sertifikayı PEM metnine çevirir."""
    import ssl

    data = path.read_bytes()
    if b"-----BEGIN CERTIFICATE-----" in data:
        text = data.decode("ascii", errors="ignore")
        if "-----END CERTIFICATE-----" not in text:
            raise ConfigurationError(f"Sertifika dosyası eksik/bozuk: {path}")
        return text.strip() + "\n"
    try:
        return ssl.DER_cert_to_PEM_cert(data)
    except Exception as exc:
        raise ConfigurationError(f"Sertifika okunamadı (PEM/DER değil): {path}") from exc


def _apply_tls_settings(http: HttpConfig, base_dir: Path, cache_dir: Path) -> None:
    """ca_bundle yolunu çözer; extra_ca_certs varsa certifi + ek sertifikalardan
    birleşik bir paket üretip ca_bundle olarak kullanır.

    Birleşik paket sayesinde aynı ayar hem şirket ağında (normal genel CA'lar)
    hem de VPN'de (VPN'in araya koyduğu kurumsal CA'lar) çalışır.
    """
    if http.ca_bundle:
        bundle = _resolve_config_relative(http.ca_bundle, base_dir)
        if not bundle.is_file():
            raise ConfigurationError(f"http.ca_bundle dosyası bulunamadı: {bundle}")
        http.ca_bundle = str(bundle)
    if isinstance(http.extra_ca_certs, str):
        http.extra_ca_certs = [http.extra_ca_certs]
    extras = [item for item in http.extra_ca_certs if str(item).strip()]
    if not extras:
        return
    if http.ca_bundle:
        base_text = Path(http.ca_bundle).read_text(encoding="ascii", errors="ignore")
    else:
        import certifi

        base_text = Path(certifi.where()).read_text(encoding="ascii", errors="ignore")
    parts = [base_text.rstrip() + "\n"]
    for raw in extras:
        cert_path = _resolve_config_relative(str(raw), base_dir)
        if not cert_path.is_file():
            raise ConfigurationError(f"http.extra_ca_certs dosyası bulunamadı: {cert_path}")
        parts.append(f"# LUM extra CA: {cert_path.name}\n" + _read_cert_as_pem(cert_path))
    cache_dir.mkdir(parents=True, exist_ok=True)
    combined = cache_dir / "lum_ca_bundle.pem"
    tmp = combined.with_suffix(".pem.tmp")
    tmp.write_text("".join(parts), encoding="ascii")
    os.replace(tmp, combined)
    http.ca_bundle = str(combined)


def load_config(path: str | Path | None = None) -> AppConfig:
    selected: Path | None = Path(path) if path else None
    if selected is None:
        selected = next(
            (candidate for candidate in config_candidates() if candidate.is_file()), None
        )
    if selected is None:
        searched = "\n".join(f"- {item}" for item in config_candidates())
        raise ConfigurationError(
            "config.toml bulunamadı. config.example.toml dosyasını EXE yanına "
            f"config.toml adıyla kopyalayın. Aranan konumlar:\n{searched}"
        )
    if not selected.is_file():
        raise ConfigurationError(f"Yapılandırma dosyası bulunamadı: {selected}")

    try:
        with selected.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"config.toml okunamadı: {exc}") from exc

    try:
        config = AppConfig(
            paths=PathsConfig(**_section(raw, "paths")),
            auth=AuthConfig(**_section(raw, "auth")),
            http=HttpConfig(**_section(raw, "http")),
            services=ServicesConfig(**_section(raw, "services")),
            columns=ColumnsConfig(**_section(raw, "columns")),
            etl=EtlConfig(**_section(raw, "etl")),
            desktop=DesktopConfig(**_section(raw, "desktop")),
            config_path=selected.resolve(),
        )
    except TypeError as exc:
        raise ConfigurationError(f"config.toml alanları geçersiz: {exc}") from exc

    try:
        _apply_tls_settings(config.http, selected.resolve().parent, config.local_cache.parent)
    except OSError as exc:
        raise ConfigurationError(f"SSL sertifika ayarı uygulanamadı: {exc}") from exc

    validate_config(config)
    return config


def validate_config(config: AppConfig) -> None:
    if config.auth.token_refresh_minutes >= config.auth.token_valid_minutes:
        raise ConfigurationError(
            "token_refresh_minutes, token_valid_minutes değerinden küçük olmalı."
        )
    if config.etl.max_workers < 1:
        raise ConfigurationError("etl.max_workers en az 1 olmalı.")
    if config.etl.approved_meter_max_workers < 1:
        raise ConfigurationError("etl.approved_meter_max_workers en az 1 olmalı.")
    if config.etl.approved_meter_pending_factor < 1:
        raise ConfigurationError("etl.approved_meter_pending_factor en az 1 olmalı.")
    if config.etl.hourly_max_workers < 1:
        raise ConfigurationError("etl.hourly_max_workers en az 1 olmalı.")
    if config.etl.hourly_pending_factor < 1:
        raise ConfigurationError("etl.hourly_pending_factor en az 1 olmalı.")
    if config.etl.hourly_write_queue_size < 1:
        raise ConfigurationError("etl.hourly_write_queue_size en az 1 olmalı.")
    if config.etl.approved_meter_hourly_write_queue_size < 1:
        raise ConfigurationError("etl.approved_meter_hourly_write_queue_size en az 1 olmalı.")
    if config.etl.approved_meter_hourly_pending_factor < 1:
        raise ConfigurationError("etl.approved_meter_hourly_pending_factor en az 1 olmalı.")
    if config.desktop.page_size < 1:
        raise ConfigurationError("desktop.page_size en az 1 olmalı.")
    if config.desktop.query_threads < 1:
        raise ConfigurationError("desktop.query_threads en az 1 olmalı.")
    low, high = HOURLY_PAGE_SIZE_RANGE
    if not low <= config.etl.hourly_page_size <= high:
        raise ConfigurationError(
            f"etl.hourly_page_size {low:,}–{high:,} arasında olmalı (EPYS sınırı; daha büyük "
            "değerler RCORE-1042 '... adet kayıttan fazlası bir seferde sorgulanamaz' hatası verir)."
            .replace(',', '.'))
    if config.etl.hourly_read_timeout_seconds < 0:
        raise ConfigurationError("etl.hourly_read_timeout_seconds 0 (kapalı) veya pozitif olmalı.")
    if config.etl.hourly_adaptive_max_workers < 0:
        raise ConfigurationError("etl.hourly_adaptive_max_workers 0 (kapalı) veya pozitif olmalı.")
