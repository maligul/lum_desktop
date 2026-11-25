# LÜM A1 — Saatlik Tüketim Performans Teşhisi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Üretim/tüketim API gecikmesini aynı ID örneği ve sıralı worker turlarıyla ölçmek; mevcut ETL motoruna ve kalıcı saatlik veriye dokunmadan güvenli rapor üretmek.

**Architecture:** Mevcut `scripts/diagnose_hourly_speed.py` ve `ApiClient` korunur. `ApiClient` isteğe bağlı, varsayılanda kapalı istek olayları sunar; teşhis betiği sabit aylık özet snapshot'ı üzerinden seçilen ID'leri her tur yeniden kullanır. Çıktılar tek bir kullanıcının belirlediği JSON dosyasına atomik yazılır.

**Tech Stack:** Python >=3.12 (projede Python 3.14 kullanılıyor), requests/urllib3, pytest, argparse, PyArrow/DuckDB yalnızca mevcut aylık özet ID'lerini okumak için.

**Spec:** `docs/superpowers/specs/2026-10-09-lum-a-performance-reliability-design.md` (Bölüm 4; genel sınırlar 2 ve kabul 8).

## Global Constraints

- Başlangıç kodu `LUM_Desktop_MVP_v0.1.21.zip`; yalnız 4. ekranın `hourly_detail` teşhisi, 5/6. ekranların iş mantığı değişmez.
- EPYS/CAS canlı testlerini yalnız kullanıcı Windows bilgisayarında yapar; otomatik testte internet kapalı veya mock'tur.
- Varsayılan komut ve rapor anahtarları korunur; `--execute` verilmedikçe TGT/API isteği kesinlikle yoktur.
- Worker: 1–20; örnek: veri türü başına 1–50; ilk öneri yalnız `consumption`, 50 ID, sırayla 4,8,12 worker.
- `config.toml`, parola/TGT, kalıcı Parquet, ETL manifest/checkpoint ve TLS ayarları değiştirilmez; teşhis JSON'unda gizli değer bulunmaz.
- Bir turda hata varsa sonraki worker turu başlamaz. Her biten tur atomik kaydedilir; UI/EXE geliştirmesi bu plana dahil değildir.

## Review Focus

1. Sadece tüketim URL'si tanımlıyken `--dataset consumption` önizleme ve çalıştırma kabul edilir; üretim URL'si aranmaz (Task 1).
2. Boş kaynak veya 1–50 dışı örnek, 1–20 dışı worker ve tekrar eden seviyeler güvenli, anlaşılır hata verir (Task 1 ve 3).
3. 401→yenileme, 429/500 retry, timeout ve bozuk JSON için olaylar ve sonuç hata durumunu doğru gösterir; bilinmeyen retry sayısı `null` olur (Task 2).
4. Bir tur başarısızken sonraki tur çağrılmaz; ilk turun dosyası bozulmadan kalır (Task 3).
5. Yanıt gövdesi, token, tam URL ve HTTP başlıkları rapora sızmaz; telemetry callback arızası normal isteği bozmaz (Task 2 ve 4).

---

### Task 1: Dataset filtresi ve kaynak snapshot'ı

**Files:**
- Modify: `scripts/diagnose_hourly_speed.py:140-179`.
- Test: `tests/test_hourly_speed_diagnostic.py`.

**Interfaces:**
- Produce: `resolve_sample(config: AppConfig, layout: RootLayout, period: str, datasets: tuple[str, ...], count: int, seed: int) -> tuple[str, dict[str, list[Any]], dict[str, int]]`. Kaynak `RunCatalog.latest("monthly_summary", period)` **tek kez** seçilir; `RunCatalog.files(run, dataset)` + `distinct_values(files, column)` kullanılır.
- CLI: `--dataset {both,production,consumption}` (default `both`); `--per-dataset` ve mevcut `--workers` çalışır.

- [ ] **Step 1: Başarısız test yaz.** `test_consumption_only_uses_only_consumption_url_and_one_monthly_run`: yalnız tüketim URL'si ver, `RunCatalog.latest` çağrısını say; source `run_id` bütün örneklere aynıdır, üretim URL'si aranmaz. `test_preview_never_authenticates_or_writes`: `TgtProvider.get`/`ApiClient.request_json` çağrısı hata verecek şekilde monkeypatch edilir, `--execute` yokken 0 çağrı; hiç `_batches`/Parquet değişimi yoktur. Eski `sample_ids` tekrar üretilebilirlik testini koru.
- [ ] **Step 2: Testi çalıştır ve beklenen kırmızı sonucu kaydet.** `python -m pytest tests/test_hourly_speed_diagnostic.py -q` → yeni test FAIL, eski testler PASS olmalı.
- [ ] **Step 3: `resolve_sample(...)` ve `--dataset` uygula.** `DATASETS` ile geriye dönük `both` davranışını koru; yalnız seçili URL'ler `require_urls`'a iletilir; kaynak boşsa servise gitmeden açıklayıcı hata; seçilmiş ID listesi + kaynağın `run_id`'si rapor modeli için döner. Snapshot ilk turdan sonra yeniden seçilmez.
- [ ] **Step 4: Aynı testleri tekrar çalıştır.** Beklenen: yeni ve mevcut testler PASS.
- [ ] **Step 5: Bağımsız değişikliği commit et.** `git add scripts/diagnose_hourly_speed.py tests/test_hourly_speed_diagnostic.py && git commit -m "feat: freeze hourly diagnostic source sample"`.

### Task 2: İsteğe bağlı, güvenli ApiClient telemetrisi

**Files:**
- Modify: `src/lum_app/api/client.py:18-125`.
- Create: `src/lum_app/api/diagnostic_events.py` (salt veri sözleşmesi ve güvenli alıcı).
- Create: `tests/test_api_diagnostic_events.py`.
- Test: `tests/test_hourly_speed_diagnostic.py`.

**Interfaces:**
- `ApiClient(http: HttpConfig, tgt_provider: TgtProvider, *, diagnostic_sink: Callable[[dict[str, Any]], None] | None = None)`; mevcut iki konumsal parametre değişmez.
- `ApiClient.diagnostic_context(*, dataset: str, source_id: str, page: int | None = None) -> AbstractContextManager[None]`: yalnız geçerli worker thread'i için bağlam, `finally` ile temizlenir. Nested/ardışık çağrıda bağlam karışmaz.
- Olay şeması: `dataset`, `source_id`, `page`, `auth_attempt`, `tgt_seconds`, `http_seconds`, `json_seconds`, `validation_seconds`, `response_elapsed_seconds: float | None`, `body_bytes: int | None`, `transport_retry_count: int | None`, `status_code: int | None`, `result: str`; olayda token/URL/header/body yoktur.
- `diagnostic_sink=None` normal yolda ek çıktı oluşturmaz; sink exception yalnız eksik telemetri sayacına kaydedilir, istek sonucu korunur.

- [ ] **Step 1: Başarısız testleri yaz.** Parametrize sahte Session/Response ile `200`, `401→200`, `403→403`, `429`, `500`, `ReadTimeout`, bozuk JSON, `body.content.items` şema hatası ve çok sayfa. `test_no_sink_keeps_request_semantics`: auth çağrı sayısı/payload/retry değişmez. `test_sink_error_does_not_fail_request`: sink `RuntimeError` üretse bile yanıt başarılı. `test_parallel_trace_contexts_do_not_mix`: 2 işçi kaynak ID'leri ayrık. `test_unobservable_transport_retries_are_none`: kanıt yoksa null.
- [ ] **Step 2: Testi çalıştır.** `python -m pytest tests/test_api_diagnostic_events.py -q` → FAIL (yeni arayüz henüz yok).
- [ ] **Step 3: İstek sınırında zamanlamaları ekle.** `perf_counter()` ile TGT get, `session.request`, `response.json`, `_validate_service_status` ayrılır; hata yolunda `finally` olay üretir. `response.elapsed` ham değer olarak, `len(response.content)` **açılmış gövde** olarak tutulur; bilinmeyen retry `None`. Her olay yalnız whitelist anahtarlarıyla yayılır; hedef callback'e hassas nesneler verilmez.
- [ ] **Step 4: Telemetriyi `fetch_one` içinde etkinleştir.** `diagnostic_context` kullan; eski `Fake Client`'larda bu metot bulunmuyorsa mevcut `fetch_one` testi çalışmaya devam etsin. `page` konumunu mevcut sayfalama davranışını değiştirmeden bağla.
- [ ] **Step 5: Testleri çalıştır.** `python -m pytest tests/test_api_diagnostic_events.py tests/test_hourly_speed_diagnostic.py tests/test_hourly_pipeline.py -q` → PASS; mevcut `ApiClient` kullanıcıları aynı sonuçları alır.
- [ ] **Step 6: Commit.** `git add src/lum_app/api/client.py src/lum_app/api/diagnostic_events.py tests/test_api_diagnostic_events.py tests/test_hourly_speed_diagnostic.py && git commit -m "feat: add opt-in safe API timing events"`.

### Task 3: Sıralı worker turları ve atomik JSON raporu

**Files:**
- Modify: `scripts/diagnose_hourly_speed.py:62-230`.
- Test: `tests/test_hourly_speed_diagnostic.py`.

**Interfaces:**
- CLI: `--worker-levels 4,8,12` (optional; yoksa mevcut `--workers` ile tek tur); `--dataset consumption` ile turlar yalnız tüketim içindir.
- `parse_worker_levels(value: str | None, fallback: int) -> tuple[int, ...]`: sırayı korur; boş/tekrarlı/1–20 dışı reddeder.
- `summarize_round(records: list[dict[str, Any]], *, dataset: str, workers: int, elapsed_seconds: float) -> dict[str, Any]`: `success_per_second = success / elapsed_seconds`, `completed_per_second = sampled / elapsed_seconds`, `rows_per_second = sum(success rows)/elapsed_seconds`; p50/p90/p95/p99 ve max; `percentile_method` alanı.
- `run_round(...) -> tuple[list[dict[str, Any]], float]`; turlar **sıralı** çalışır, her tur aynı `selected` listesini kullanır.
- `write_report(path: Path, report: dict[str, Any]) -> None`: `atomic_write_json` kullanır; seçilen `--output` dışında yazım yok.
- Rapor şeması `schema_version: 2`, `source_monthly_run_id`, `sample_ids_by_dataset`, `rounds`, `stop_reason`, mevcut üst düzey `summary`, `requests`, `workers` ve zamanlama alanları (tek turda aynı anlam).

- [ ] **Step 1: Başarısız testleri yaz.** `test_same_ids_every_round` (50 ID, 4/8/12), `test_stop_on_error_and_keep_first_round` (tur 1 hata, tur 2 hiç çağrılmıyor), `test_round_uses_wall_clock_including_errors` (2 success + 1 error, 10sn → 0.2 success/sn), `test_atomic_report_after_each_round` (JSON yarım kalmaz), `test_worker_levels_validation` (0,21,4,4,boş reddi), `test_zero_samples_fails_without_execute`.
- [ ] **Step 2: Testi çalıştır.** `python -m pytest tests/test_hourly_speed_diagnostic.py -q` → yeni testler FAIL.
- [ ] **Step 3: Tur yürütücüsünü ve rapor yazımını uygula.** İlk bağlantının ölçüme dahil olduğunu, tur sırasını ve ilk TGT ısınmasının (varsa) ayrı olduğunu kaydet; gizli ısınma isteği yok. `--execute` yokken yalnız örnek/tur önizlemesi. `max_attempts` uygulama düzeyindeki retry limitidir, fiziksel request sayısı olarak sunulmaz. Hata içeren tur raporda kalır; ileri tur yok.
- [ ] **Step 4: Tüm rapor/geriye uyum testlerini çalıştır.** `python -m pytest tests/test_hourly_speed_diagnostic.py tests/test_api_diagnostic_events.py -q` → PASS.
- [ ] **Step 5: Commit.** `git add scripts/diagnose_hourly_speed.py tests/test_hourly_speed_diagnostic.py && git commit -m "feat: compare hourly worker levels safely"`.

### Task 4: Kullanıcı ölçüm rehberi ve A1 kabul kapısı

**Files:**
- Modify: `README.md` (saatlik teşhis alt başlığı; diğer bölümleri koru).
- Create: `docs/hourly-consumption-benchmark.md`.
- Test: `tests/test_hourly_speed_diagnostic.py`.

**Interfaces:**
- Kullanıcı komutu: `.\.venv\Scripts\python.exe scripts\diagnose_hourly_speed.py --config config.toml --period 2026-08 --dataset consumption --per-dataset 50 --worker-levels 4,8,12 --max-attempts 1 --output hourly_consumption_comparison.json --execute`.
- Önizleme aynı komuttan `--execute` çıkarılarak yapılır.

- [ ] **Step 1: Güvenli önizleme ve başarısız tur testlerini son kez çalıştır.** `python -m pytest tests/test_hourly_speed_diagnostic.py tests/test_api_diagnostic_events.py -q` → PASS; başarısız test varsa dur.
- [ ] **Step 2: Belgeleri yaz.** İlk canlı denemede 50 ID/4→8→12; hata olursa durma, 16/20 için kullanıcı seçimi, hiçbir config kalıcı değişikliği yok, rapor kurum içidir, ölçümün ilk bağlantı + JSON içerdiğini açıkla; p99'un küçük örneklem sınırlamasını belirt.
- [ ] **Step 3: Geniş gerileme testleri.** `python -m pytest tests/test_hourly_pipeline.py tests/test_monthly_pipeline.py tests/test_new_pipelines.py tests/test_staging.py -q` → PASS; bağımlılık yoksa FAIL/SKIP'i açıkça bildir, PASS iddia etme.
- [ ] **Step 4: Commit.** `git add README.md docs/hourly-consumption-benchmark.md && git commit -m "docs: add safe hourly consumption benchmark guide"`.

**A1 teslim kapısı:** Windows'ta yalnız kullanıcı canlı testi çalıştırır. Raporu paylaştıktan sonra worker seviyesi için veri temelli karar verilir; performans kazanımı garanti edilmez. A1 tamamlanması A2/A3'ü otomatik tamamlamaz.
