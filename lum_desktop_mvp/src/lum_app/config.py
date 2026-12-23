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
    mirror_enabled: bool = True          # v0.1.50 local copies of completed runs
    mirror_max_gb: float = 20.0


RISK_CHECKS = ('K1', 'K2', 'K3', 'K4', 'K5', 'K6', 'K7', 'K8', 'K9', 'K10')
IF_FEATURES = ('cv', 'zero_hour_ratio', 'night_share', 'capacity_factor', 'per_kw_avg', 'peak_to_power',
               'mom_ratio')


def _default_weights() -> dict[str, float]:
    return {'K1': 3.0, 'K2': 2.0, 'K3': 2.0, 'K4': 2.0, 'K5': 3.0, 'K6': 2.0, 'K7': 1.0, 'K8': 1.0, 'K9': 2.0, 'K10': 2.0}


@dataclass(slots=True)
class RiskConfig:
    """v0.1.49 risk analysis settings (optional [risk] section)."""
    solar_source_types: list[str] = field(default_factory=lambda: ['Güneş'])
    night_hours: list[int] = field(default_factory=lambda: [22, 23, 0, 1, 2, 3, 4])
    min_hours: int = 500
    min_peers: int = 10
    min_group_meters: int = 3
    peer_z: float = 3.5
    group_z: float = 3.0
    jump_up_ratio: float = 3.0
    jump_down_ratio: float = 0.75
    jump_floor_kwh: float = 1000.0
    count_jump_ratio: float = 0.20
    count_jump_min: int = 50
    night_min_hours: int = 3
    night_min_share: float = 0.01
    zero_ratio_min: float = 0.5
    zero_ratio_percentile: float = 0.95
    weights: dict[str, float] = field(default_factory=_default_weights)
    levels: list[int] = field(default_factory=lambda: [30, 60, 80])
    production_value: str = 'supply'
    consumption_value: str = 'withdrawal'
    installed_power: str = 'installedPower'
    contract_power: str = 'facilityContractPower'
    city_column: str = 'city.value'   # Ekran 2 şehir sütunu (22.12: `region` hep TR1, kullanılmaz)
    # v0.1.51 K6 Isolation Forest
    if_contamination: float = 0.02
    if_min_rows: int = 200
    if_features: list[str] = field(default_factory=lambda: list(IF_FEATURES))
    # v0.1.51 K5 usulsüzlük benzerliği
    k5_before_months: int = 3
    k5_min_signatures: int = 5
    k5_neighbors: int = 5
    k5_similarity_min: float = 0.8
    # v0.1.52 K9 güç sınırı: LÜM is clipped at the power in EPYS, Ekran 5 is raw
    power_over_tolerance: float = 0.02     # hour counted "over" above power × 1.02
    power_cap_tolerance: float = 0.005     # hour counted "at the ceiling" within ±0.5 % of power
    k9_over_hours: int = 3
    k9_cap_hours: int = 10
    # v0.1.53: minimum deviation from the reference (fraction; 0 = only the z threshold decides)
    k2_min_deviation: float = 0.0
    k4_min_deviation: float = 0.0
    # v0.1.53 K10 güneş baz profili (land plants of the company, per day and hour)
    k10_min_deviation: float = 0.30        # |level − 1| for a finding (0,30 = %30, both directions)
    k10_min_correlation: float = 0.70      # hourly shape similarity below this is a finding
    k10_min_reference: int = 5             # land plants a company needs for its own reference
    k10_min_reference_cf: float = 0.05     # hours with reference capacity factor below this are ignored
    # Rooftop plants' reference (land plants are always compared with land plants), user 23.12:
    # 'land' = rooftop vs the land profile (default), 'roof' = rooftop vs rooftop.
    k10_roof_reference: str = 'land'


def _risk_config(raw: dict[str, Any]) -> RiskConfig:
    values = dict(raw)
    legacy = values.pop('region_columns', None)   # before 22.12: ['region', 'city.value']
    if legacy and 'city_column' not in values:
        values['city_column'] = str(list(legacy)[-1])
    weights = _default_weights()
    for key, value in dict(values.pop('weights', {}) or {}).items():
        weights[str(key)] = float(value)
    return RiskConfig(**values, weights=weights)


@dataclass(slots=True)
class AppConfig:
    paths: PathsConfig = field(default_factory=PathsConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    http: HttpConfig = field(default_factory=HttpConfig)
    services: ServicesConfig = field(default_factory=ServicesConfig)
    columns: ColumnsConfig = field(default_factory=ColumnsConfig)
    etl: EtlConfig = field(default_factory=EtlConfig)
    desktop: DesktopConfig = field(default_factory=DesktopConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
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
            risk=_risk_config(_section(raw, "risk")),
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


def _validate_risk(risk: RiskConfig) -> None:
    if not risk.night_hours or any(not isinstance(h, int) or not 0 <= h <= 23
                                   for h in risk.night_hours):
        raise ConfigurationError('[risk] night_hours 0–23 arası saatlerden oluşmalı.')
    for name in ('peer_z', 'group_z', 'jump_up_ratio', 'jump_down_ratio', 'count_jump_ratio',
                 'night_min_share', 'zero_ratio_min', 'zero_ratio_percentile', 'jump_floor_kwh'):
        if not float(getattr(risk, name)) > 0:
            raise ConfigurationError(f'[risk] {name} sıfırdan büyük olmalı.')
    for name in ('min_hours', 'min_peers', 'min_group_meters', 'count_jump_min', 'night_min_hours'):
        if int(getattr(risk, name)) < 1:
            raise ConfigurationError(f'[risk] {name} en az 1 olmalı.')
    levels = list(risk.levels)
    if len(levels) != 3 or not 0 < levels[0] < levels[1] < levels[2] < 100:
        raise ConfigurationError('[risk] levels artan üç eşik olmalı (0–100 arası), ör. [30, 60, 80].')
    if not 0 < float(risk.if_contamination) <= 0.5:
        raise ConfigurationError('[risk] if_contamination 0 ile 0,5 arasında olmalı (ör. 0.02).')
    if int(risk.if_min_rows) < 20:
        raise ConfigurationError('[risk] if_min_rows en az 20 olmalı.')
    unknown = [f for f in risk.if_features if f not in IF_FEATURES]
    if not risk.if_features or unknown:
        raise ConfigurationError(f'[risk] if_features yalnız şunlardan seçilebilir: {", ".join(IF_FEATURES)}'
                                 + (f' (bilinmeyen: {", ".join(unknown)})' if unknown else ''))
    for name, least in (('k5_before_months', 1), ('k5_min_signatures', 2), ('k5_neighbors', 1)):
        if int(getattr(risk, name)) < least:
            raise ConfigurationError(f'[risk] {name} en az {least} olmalı.')
    for name in ('power_over_tolerance', 'power_cap_tolerance'):
        if not 0 <= float(getattr(risk, name)) < 0.5:
            raise ConfigurationError(f'[risk] {name} 0 ile 0,5 arasında olmalı.')
    for name in ('k2_min_deviation', 'k4_min_deviation'):
        if not 0 <= float(getattr(risk, name)) < 10:
            raise ConfigurationError(f'[risk] {name} 0 ile 10 arasında olmalı (0,15 = %15).')
    if not 0 < float(risk.k10_min_deviation) < 10:
        raise ConfigurationError('[risk] k10_min_deviation 0 ile 10 arasında olmalı (0,30 = %30).')
    if not 0 < float(risk.k10_min_correlation) <= 1:
        raise ConfigurationError('[risk] k10_min_correlation 0 ile 1 arasında olmalı.')
    if risk.k10_roof_reference not in ('roof', 'land'):
        raise ConfigurationError("[risk] k10_roof_reference 'roof' ya da 'land' olmalı.")
    if int(risk.k10_min_reference) < 1:
        raise ConfigurationError('[risk] k10_min_reference en az 1 olmalı.')
    if not 0 <= float(risk.k10_min_reference_cf) < 1:
        raise ConfigurationError('[risk] k10_min_reference_cf 0 ile 1 arasında olmalı.')
    for name in ('k9_over_hours', 'k9_cap_hours'):
        if int(getattr(risk, name)) < 1:
            raise ConfigurationError(f'[risk] {name} en az 1 olmalı.')
    if not 0 < float(risk.k5_similarity_min) < 1:
        raise ConfigurationError('[risk] k5_similarity_min 0 ile 1 arasında olmalı (ör. 0.8).')
    for key, value in risk.weights.items():
        if key not in RISK_CHECKS:
            raise ConfigurationError(f'[risk.weights] Bilinmeyen kontrol: {key}')
        if float(value) < 0:
            raise ConfigurationError(f'[risk.weights] {key} ağırlık negatif olamaz.')


def validate_config(config: AppConfig) -> None:
    _validate_risk(config.risk)
    if not float(config.desktop.mirror_max_gb) > 0:
        raise ConfigurationError('[desktop] mirror_max_gb sıfırdan büyük olmalı.')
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
