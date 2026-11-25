# LÜM E0 — Salt Okunur Eşleştirme Teşhisi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Üçüncü ekranın LÜM Özet + Onaylı Sayaç eşleştirmesini değiştirmeden, seçili dönem ve run çiftinde **tüm** eşleşmeyen özet kayıtlarını, olası nedenlerini ve satır çoğalmasını kanıtlanabilir biçimde raporlayan, EPYS'ye bağlanmayan bir Windows CLI tanı aracı sağlamak.

**Architecture:** Kaynak dosyalar yalnız `RunCatalog` aracılığıyla çözülür; karşılaştırma DuckDB üzerinden Parquet'i salt okunur tarar. Mevcut `QueryEngine.merged_source()` koşulu tek bir SQL yardımcı işlevi olarak paylaşılır; eşleşmeyen satırlara yönelik bağımsız hipotezler üretim eşleştirmesini etkilemez. Büyük ayrıntı çıktısı DuckDB `COPY` ile yerel Parquet'e akıtılır, küçük JSON özet ve maskeli CSV örnek kullanıcı bilgisayarına yazılır.

**Tech Stack:** Python `>=3.12,<3.15` (kullanıcı: 3.14), DuckDB `>=1.5,<2`, PyArrow, pytest, argparse, mevcut `src/lum_app/` kaynak düzeni; hedef ortam Windows/kurumsal SMB.

**Spec:** `docs/superpowers/specs/2026-10-12-lum-user-experience-data-governance-reporting-design.md` (özellikle bölüm 1, 2, 7, 9, 10 ve 11). Kullanıcı onaylı yürütme sırası E0 → A → B1 → B2 → C → D1 → D2 → D3; gerçek tanı çıktısı sonrasında E1 bug fix'i ayrıca tasarlanacak.

## Global Constraints

- Baz kod `LUM_Desktop_MVP_v0.1.22_A1.zip`; uygulamada Python 3.14, PySide6, DuckDB, Parquet kullanılır. Mevcut üçüncü ekran `src/lum_app/desktop/screens/merged.py` değiştirilmez.
- Teknik `run_id`, ham Parquet şemaları, manifestler, `config.toml` `[columns]` ve servis payload/dönem formatları değiştirilmez. İstek dönemi `YYYY-MM` kalır.
- **Sıfır ağ çağrısı:** CAS/EPYS auth veya `ApiClient` kullanılmaz; `layout.ensure()` çalıştırılmaz; `src/lum_app/api/` ve ETL çekim pipeline'larına dokunulmaz.
- `QueryEngine.merged_source()` eşleştirme mantığı `CAST(s.<summary_meter_id> AS VARCHAR) = CAST(m.<approved_meter_id> AS VARCHAR) AND CAST(s._lum_period AS VARCHAR) = CAST(m._lum_period AS VARCHAR)` biçiminde **aynen** korunur. `LEFT JOIN` fan-out davranışı da korunur.
- `MergedPage.build_source_sql()` öncelikle `approved_meter_normalized` veri setini, yoksa `approved_meter` veri setini kullanır; E0 bu seçimi aynen tekrarlar. Özet türü `production|consumption|irregularity` kullanıcı tarafından seçilir.
- EIC hipotezi için mevcut `etl/helpers.py::meter_id_from_eic` kuralı referanstır: `40Z` prefix, `str(value).strip()[4:-1]`, sol sıfırları kaldır, yalnız tam sayısal metin kabul et. Bu hipotez asla otomatik join düzeltmesi olmaz.
- Tüm eşleşmeyen özet **satırları** raporlanır; tekrar eden özet satırları kaybolmaz. `n:n` / çoklu adaylar yalnız belirsiz sınıfında raporlanır; normalizasyon sonucu sahte kesin eşleşme yazılmaz.
- Büyük kaynaklar `fetchall()` veya Pandas `read_parquet()` ile tamamen RAM'e alınmaz. DuckDB üzerinde sunucu tarafı sayım/ilişkilendirme ve yerel diske akış kullanılır; gerektiğinde temp spill **yerel** klasöre yönlendirilir.
- Detay çıktıları varsayılan olarak `AppConfig.local_cache` altında **yerel** benzersiz tanı klasörüne yazılır. Ortak veri köküne/altına hedef verilirse reddedilir; hiçbir kaynak dosyaya yazılmaz veya kaynak silinmez. Hata hâlinde tamamlanmamış sonuçlar 'başarılı rapor' sayılmaz.
- JSON özet hiçbir parola/TGT/URL/header veya ham kimlik listesi barındırmaz. Kısa CSV örnekler varsayılan maskelidir; tam kimlikli Parquet ayrıntısı sadece yerel bilgisayarda tutulur. Kullanıcının paylaşması gereken dosyalar belirtilir.
- EPYS bağlantısı yalnız kullanıcının bilgisayarında mevcuttur; bu araç için **bağlantıya gerek yoktur**. Testler sahte Parquet/manifestlerle çalışır; canlı veri üzerinde sorgu E0 kodu tesliminden sonra kullanıcı tarafından yürütülür.

## Review Focus

1. **NULL kimlik/dönem ve tamamen boş dosya:** Orijinal `=` koşulu NULL'ları eşleştirmez; boş sayaç kaynağında kaynak yok hatası ile '0 eşleşme' açıkça ayrılır (Task 1, 2, 3).
2. **Farklı veri tipi, baştaki sıfır, EIC/Unicode gizli karakter:** SQL `CAST` ile mevcut davranış korunur; hipotez sonuçları kesin eşleşme olarak sunulmaz ve çarpışmalar belirsiz görünür (Task 2, 3).
3. **N:N ilişkisi, yinelenen özet satırları, iki sayaç versiyonu:** Matched/unmatched sayıları **özet satırı**, sonuç satırı ve çoğalma birbirinden ayrı doğru hesaplanır (Task 2, 3, 4).
4. **Eski manifest, eksik Parquet, yanlış dönem, uygun olmayan yol/symlink:** Açıklayıcı hata verir, başka dönem veya ortak klasör dosyası yanlışlıkla rapora alınmaz; kaynaklar değişmez (Task 1, 5).
5. **Büyük veri, disk doluluğu, yarım rapor ve hassas kimlik:** Tam tarama akışla yazılır; rapor ancak tamamlandığında ilan edilir, örnekler maskeli kalır, kaynak hash'leri sabittir (Task 4, 5).

---

## Dosya sorumluluk haritası

| Dosya | Sorumluluk |
|---|---|
| `src/lum_app/storage/merge_diagnostics.py` **yeni** | Run çifti doğrulama, dosya çözme, teşhis yürütme/orchestration |
| `src/lum_app/storage/merge_diagnostic_rules.py` **yeni** | Baz eşleşme sayıları, eşleşmeyen satır SQL'i, ayrı normalizasyon hipotezleri ve belirsizlik analizi |
| `src/lum_app/storage/merge_diagnostic_output.py` **yeni** | Yerel, akış tabanlı Parquet ayrıntı; JSON özet; maskeli örnek; atomik sonuç yayımlama |
| `src/lum_app/storage/query.py` **küçük değişiklik** | Mevcut `merged_source()` ile teşhisin kullanacağı **tek** exact-join SQL predicate'i |
| `scripts/diagnose_merge.py` **yeni** | argparse giriş noktası, parametre denetimi, sonucun yolu/durumu; auth import etmeyen CLI |
| `tests/test_merge_diagnostic_sources.py` **yeni** | Dönem/run/dataset seçimi, path/katalog doğrulama |
| `tests/test_merge_diagnostic_baseline.py` **yeni** | Var olan LEFT JOIN ile eşdeğer hesap, 1:N/N:N, null ve duplicate |
| `tests/test_merge_diagnostic_rules.py` **yeni** | Hipotezler ve çoklu adayların belirsizliği |
| `tests/test_merge_diagnostic_output.py` **yeni** | Tam detay sayısı, atomiklik, maskeleme, no-write |
| `tests/test_merge_diagnostic_cli.py` **yeni** | Uçtan uca CLI, sadece yerel çıktı, argüman hataları |
| `README.md` veya `docs/merge-diagnostics.md` | Windows kullanımı, çıktı paylaşımı, sınırlar |

### Task 1: Doğru iki run'ın ve gerçek kaynak dosyalarının salt okunur seçimi

**Files:**
- Create: `src/lum_app/storage/merge_diagnostics.py`
- Create: `tests/test_merge_diagnostic_sources.py`

**Interfaces:**
- `@dataclass(frozen=True, slots=True) class MergeDiagnosticSources`: `period: str`, `dataset: str`, `summary_run_id: str`, `meter_run_id: str`, `meter_dataset: str`, `summary_files: tuple[Path, ...]`, `meter_files: tuple[Path, ...]`, `summary_meter_id: str`, `meter_meter_id: str`, `summary_columns: tuple[ColumnInfo, ...] | None`, `meter_columns: tuple[ColumnInfo, ...] | None`, `raw_meter_files: tuple[Path, ...] | None` (normalizasyon öncesi kaynak mevcutsa, yalnız tanı amaçlı).
- `resolve_merge_sources(config: AppConfig, layout: RootLayout, *, period: str, dataset: str, summary_run_id: str, meter_run_id: str) -> MergeDiagnosticSources`.
- Sadece `RunCatalog.get`, `RunCatalog.files`, `RunCatalog.resolve_columns`, `normalize_period` kullanılır. Kaynak kimlikleri/period manifestten doğrulanır; dosyalar gerçek kökün içinde bulunmalıdır (`resolve()` + `relative_to()`, symlink dâhil); dosya yoksa `DatasetNotFoundError`/`ConfigurationError`.

- [ ] **Step 1 — Önce test yaz.** `test_source_selection_matches_merged_page`: iki gerçek `RunStore` fixture'ı oluştur; `monthly_summary/production` ve `approved_meter/approved_meter_normalized` içinden doğru dosyalar; normalized yoksa `approved_meter` fallback; normalized varsa ham `approved_meter` dosyaları `raw_meter_files` ile yalnız karşı olgu analizi için ayrıca izlenir; period ve `config.columns` aynen seçilir. `test_wrong_period_and_group_rejected`, `test_missing_file_rejected`, `test_manifest_path_escape_or_symlink_rejected`, `test_missing_dataset_explicit_error`: her birinde beklenen `ConfigurationError` veya `DatasetNotFoundError`, ortak alan/manifest değişmez. Durumu `partial` olan seçili geçmiş run da veri içeriyorsa açıkça raporda işaretlenebilir; `running` status ve dosya yarışı için çalıştırma reddedilir.
- [ ] **Step 2 — Kırmızı testi doğrula.** `python -m pytest tests/test_merge_diagnostic_sources.py -q` → yeni API olmadığından FAIL.
- [ ] **Step 3 — Yukarıdaki dataclass ve fonksiyonu uygula.** Seçili run'ları *latest* ile sessizce değiştirme; `config.columns.summary_meter_id` ve `approved_meter_id` fiziksel isimdir. Kaynakları ortak kökte **okunur** dosyalar olarak doğrula; hiçbir dizin oluşturma veya manifest güncelleme yok.
- [ ] **Step 4 — Testi tekrar çalıştır.** `python -m pytest tests/test_merge_diagnostic_sources.py -q` → PASS.
- [ ] **Step 5 — Commit.** `git add src/lum_app/storage/merge_diagnostics.py tests/test_merge_diagnostic_sources.py && git commit -m "feat: resolve merge diagnostic sources safely"`.

### Task 2: Mevcut birleşimin birebir tekrar üretimi ve kayıp/fan-out sayıları

**Files:**
- Modify: `src/lum_app/storage/query.py:335-386`
- Create: `src/lum_app/storage/merge_diagnostic_rules.py`
- Create: `tests/test_merge_diagnostic_baseline.py`
- Regression: `tests/test_query_export.py`

**Interfaces:**
- `merge_exact_predicate(summary_meter_id: str, meter_meter_id: str, *, summary_alias: str = "s", meter_alias: str = "m") -> str` **yeni saf fonksiyon**, `query.py` içindedir. SQL'in orijinal `CAST(... AS VARCHAR)` ve `_lum_period` metin eşitliğini değiştirmez; sütun adları `quote_identifier` ile quote edilir. `QueryEngine.merged_source()` bu fonksiyonu çağırır; metadata/projeksiyon ve LEFT JOIN korunur.
- `build_unmatched_sql(summary_sql: str, meter_sql: str, *, summary_meter_id: str, meter_meter_id: str) -> str`: `NOT EXISTS` ile aynı `merge_exact_predicate` uygulanır; **her özet satırını** bir kez döndürür, `DISTINCT` kullanmaz.
- `measure_baseline(engine: QueryEngine, connection: duckdb.DuckDBPyConnection, *, summary_sql: str, meter_sql: str, summary_meter_id: str, meter_meter_id: str) -> dict[str, int]`: `summary_rows`, `meter_rows`, `merged_result_rows`, `matched_summary_rows`, `unmatched_summary_rows`, `multi_meter_summary_rows`, `summary_duplicate_key_groups`, `meter_duplicate_key_groups`, `fanout_extra_rows`, `null_summary_key_rows`, `null_meter_key_rows`, `null_summary_period_rows`, `null_meter_period_rows` döner. `summary_duplicate_key_groups` ve `meter_duplicate_key_groups` ayrı ayrı (anahtar, dönem) çiftinde 1'den fazla satırı olan **grup sayısıdır**; `fanout_extra_rows = merged_result_rows - summary_rows` (LEFT JOIN). `merged_result_rows` mutlaka mevcut `QueryEngine.merged_source()` sonucu `COUNT(*)` ile eşit olmalı; eşleşme oranı JSON dış katmanda hesaplanır.

- [ ] **Step 1 — Önce test yaz.** `test_baseline_agrees_with_existing_merged_source`: `meterId` biri `201`, diğeri `201` → eşleşir; `202` eşleşmez; summary satırı sayısı ile LEFT JOIN sonucu doğru. `test_duplicate_and_version_counts`: aynı meter/period için 2 meter versiyonu → 1 özet satırı 2 sonuç satırı, 1 fazla satır; tekrarlanan özet anahtarları ayrıca sayılır. `test_null_key_and_period_do_not_match`: her iki tarafta NULL olsa bile mevcut `=` nedeniyle eşleşmez. `test_int_string_and_leading_zero_keep_exact_semantics`: `201` / `"201"` eşleşir, `"0201"` eşleşmez; trim/uppercase yapılmaz. `test_unmatched_sql_preserves_identical_duplicate_rows`: iki aynı eşleşmeyen özet kaydı 2 ayrı sonuç satırıdır.
- [ ] **Step 2 — Kırmızı testi doğrula.** `python -m pytest tests/test_merge_diagnostic_baseline.py tests/test_query_export.py -q` → yeni testler FAIL; mevcut testler PASS.
- [ ] **Step 3 — Exact predicate'ı çıkar ve tekrar kullan.** Eşleştirme koşulunda alanları veya join türünü değiştirme. Baseline sayımlarında `GROUP BY CAST(key AS VARCHAR), CAST(_lum_period AS VARCHAR)` ile çokluklar hesaplanabilir; her iki taraftaki `NULL` değerler join'de eşleşmez. Satır/satır sonucu `fetchall()` kullanma; sadece tek satırlık agregatları `fetchone()` ile al.
- [ ] **Step 4 — Testi tekrar çalıştır.** `python -m pytest tests/test_merge_diagnostic_baseline.py tests/test_query_export.py -q` → PASS.
- [ ] **Step 5 — Commit.** `git add src/lum_app/storage/query.py src/lum_app/storage/merge_diagnostic_rules.py tests/test_merge_diagnostic_baseline.py && git commit -m "feat: measure exact merge baseline without changing join"`.

### Task 3: Birbirinden ayrılan normalizasyon hipotezleri ve belirsiz eşleşmeler

**Files:**
- Modify: `src/lum_app/storage/merge_diagnostic_rules.py`
- Create: `tests/test_merge_diagnostic_rules.py`

**Interfaces:**
- `build_hypothesis_details_sql(engine: QueryEngine, *, summary_sql: str, meter_sql: str, unmatched_sql: str, summary_meter_id: str, meter_meter_id: str, raw_meter_sql: str | None = None) -> str`: her orijinal eşleşmeyen **satır** için ham anahtar/dönem, varsa `_lum_source_id`, hipotezlere ait aday sayıları, ayrı boolean neden bayrakları ve `classification` alanını döndüren DuckDB ilişkisi; tam kaynak satırı belleğe çekmez.
- `summarize_hypotheses(connection: duckdb.DuckDBPyConnection, details_sql: str) -> dict[str, int]`: her bayrağın satır sayısı, çakışan hipotez sayısı, belirsiz/çoklu aday, null ve açıklanamayan sayısı; sayılar sınıflar arasında toplanarak yanlış toplam üretilmez (çoklu bayraklar ayrıca belirtilir).
- Her hipotez kendi sütununda, **orijinal kaydı değiştirmeden** ölçülür: `trim_ascii`, `casefold`, `invisible_char` (NBSP, U+200B, BOM), `leading_zero_or_type`, `period_month`, `eic_40z`, `alternative_id_column` (varsa konfigüre bilinen `uniqueId` / `eic` alanları), `source_filter` (aynı run içindeki ham `approved_meter` kaynağında olup normalize edilende bulunmayan aday), `null_key`, `duplicate_or_version`, `unexplained`. Aday başına eşleşen meter satır sayısı ve **benzersiz anahtar** sayısı ayrı tutulur; 1'den fazla aday/kollizyon `ambiguous` olarak işaretlenir. Başka dönemde sadece kimlik eşleşmesi `period_mismatch` olarak ayrıca raporlanır.
- EIC için kullanılabilir bir alan yoksa hipotez `not_applicable` olur; dönüşüm Python `meter_id_from_eic` ile aynı kurala göre SQL'de uygulanır: `40Z`, `[4:-1]`, `lstrip('0')`, sayısal kontrol. `VARCHAR` ortalama/fuzzy eşleştirme yapılmaz. Güvenli sınır: hiçbir alternatif aday mevcut `QueryEngine.merged_source()` sonucuna eklenmez.

- [ ] **Step 1 — Önce tablo bazlı başarısız test yaz.** `test_separate_trim_case_invisible_hypotheses`, `test_leading_zero_is_candidate_not_auto_match`, `test_period_mismatch_and_month_parse`, `test_eic_sql_matches_meter_id_from_eic_helper`, `test_wrong_column_candidate_only_if_column_present`, `test_raw_meter_present_but_normalized_filtered_out`, `test_null_has_no_candidate`, `test_two_versions_or_colliding_keys_are_ambiguous`, `test_overlapping_hypotheses_not_double_counted`, `test_unexplained_remains_in_full_detail`. Örnek: summary `" 201"`, meter `"201"` yalnız `trim` adayı; `"0201"` + `"201"` sayısal aday ancak otomatik kesin değil; `_lum_period="2026-09"` / `"2026-09-01"` ay hipotezi; geçersiz EIC yanlış pozitif üretmez. Mevcut `merged_source()` sayıları hipotezlerden önce/sonra aynıdır.
- [ ] **Step 2 — Kırmızı testi doğrula.** `python -m pytest tests/test_merge_diagnostic_rules.py -q` → yeni testler FAIL.
- [ ] **Step 3 — SQL hipotez üretimini uygula.** Şema varlığı `engine.columns()` ile kontrol edilir, ham kolon adları allowlist'ten `quote_identifier` ile kullanılır; dosyalara yazılmaz. Sorgu tek kayıp kümesi üzerine kurulur, normalizasyonlar ayrı hesaplanır; çakışan adayları `ambiguous` yap; bilinen ama güvenli olmayan normalizasyonları `candidate_only` işaretle. `NULL` / parse edilemeyen tarihler `unknown` olarak kalır; `raw_meter_sql=None` iken `source_filter` hipotezi `not_applicable` döner; savunulamaz kesin açıklama verme.
- [ ] **Step 4 — Testi tekrar çalıştır.** `python -m pytest tests/test_merge_diagnostic_rules.py tests/test_merge_diagnostic_baseline.py -q` → PASS.
- [ ] **Step 5 — Commit.** `git add src/lum_app/storage/merge_diagnostic_rules.py tests/test_merge_diagnostic_rules.py && git commit -m "feat: classify unmatched meter candidates conservatively"`.

### Task 4: Tam ayrıntı, maskeli örnek ve atomik yerel rapor

**Files:**
- Create: `src/lum_app/storage/merge_diagnostic_output.py`
- Create: `tests/test_merge_diagnostic_output.py`

**Interfaces:**
- `write_merge_diagnostic_reports(connection: duckdb.DuckDBPyConnection, *, summary: dict[str, Any], details_sql: str, output_root: Path, sample_size: int = 30, mask_sample: bool = True) -> dict[str, Path]`.
- Oluşturulan **benzersiz** `output_root/<period>-<timestamp>-<shortid>/` yalnız tamamlandıktan sonra görünür hâle getirilir; öncesinde aynı yerel diskte geçici kardeş klasöre yazılır, sonunda rename edilir. `summary.json`: `schema_version=1`, `status="complete"` (yalnız başarıyla biten yayımlamada), sorgu zamanı, dataset, dönem, summary/meter run ID, seçili meter dataset, sütun anahtarları, tam sayılar, oranlar, hipotez sayıları, `detail_rows`, dosya adları ve uyarılar; hiçbir ham ID listesi veya gizli değer içermez.
- `unmatched_details.parquet`: DuckDB `COPY (<details_sql>) TO ... (FORMAT PARQUET, COMPRESSION ZSTD)`; **tam** eşleşmeyen her özet satırı, ham anahtar/dönem, aday/hipotez durumu, `classification`. `examples.csv`: en fazla `sample_size` (izinli 20–50) satır, seçilmiş/deterministik sıralı temsilî neden örnekleri; varsayılanda sayaç/ETSO anahtarları maske edilir. `complete` işareti yalnız `Parquet COUNT(*) == unmatched_summary_rows` ve JSON yazımı sonrası yayınlanır.
- `mask_sample` için varsayılan `True`; istenirse `--unmasked-sample` seçeneği sonraki Task 5'te sağlanır. `summary.json` yalnız relatif çıktı adlarını içerir, tam dosya yollarını veya komut argümanlarındaki kimlik/secret'ları içermez. `output_root` yerel geçerli konum olmalı; ortak kök koruması Task 5'te doğrulanır.

- [ ] **Step 1 — Önce test yaz.** `test_all_unmatched_rows_exported_without_deduplication` (50 eşleşmeyen özet satırı → tam 50 Parquet satırı), `test_masked_sample_has_no_raw_key`, `test_unmasked_sample_requires_explicit_opt_in`, `test_sample_size_max_50_and_default_30`, `test_failed_copy_does_not_publish_complete_report` (`COPY` yapay hata / disk dolu), `test_json_contains_no_secrets_or_absolute_shared_paths`, `test_complete_marker_only_when_counts_agree`. Kaynak Parquet ve manifest hash'leri yazmadan önce/sonra aynı kalır.
- [ ] **Step 2 — Kırmızı testi doğrula.** `python -m pytest tests/test_merge_diagnostic_output.py -q` → yeni testler FAIL.
- [ ] **Step 3 — Yazıcıyı uygula.** Büyük detay `fetchall` yok; sadece küçük `summary` dict ve sınırlı CSV örneği bellek içinde. JSON'da UTF-8 ve Türkçe düzgün; `atomic_write_json` yalnız **yerel rapor staging** altında kullanılabilir. Hata sonrası yarım staging temizlenir veya başarısız olarak açık işaretlenir; kaynaklara dokunulmaz. Benzersiz çıktı dizini diğer tanıları ezmez.
- [ ] **Step 4 — Testi tekrar çalıştır.** `python -m pytest tests/test_merge_diagnostic_output.py -q` → PASS.
- [ ] **Step 5 — Commit.** `git add src/lum_app/storage/merge_diagnostic_output.py tests/test_merge_diagnostic_output.py && git commit -m "feat: export complete local merge diagnostic reports"`.

### Task 5: Windows CLI orkestrasyonu, ağsız yürütme ve giriş doğrulama

**Files:**
- Modify: `src/lum_app/storage/merge_diagnostics.py`
- Create: `scripts/diagnose_merge.py`
- Create: `tests/test_merge_diagnostic_cli.py`
- Test: `tests/test_merge_diagnostic_sources.py`, `tests/test_merge_diagnostic_output.py`

**Interfaces:**
- `run_merge_diagnostic(config: AppConfig, *, period: str, dataset: str, summary_run_id: str, meter_run_id: str, output_root: Path | None = None, sample_size: int = 30, mask_sample: bool = True) -> dict[str, Path]`: Task 1 kaynaklarını çözer; Task 2 baseline; Task 3 hipotezler; Task 4 çıktı. `QueryEngine(threads=config.desktop.query_threads, schema_cache_dir=None)` kullanılır; `duckdb.connect(':memory:')` ve yerel `temp_directory`/spill dosyaları yalnız rapor staging konumunda tutulur. Hedef ortak kökün içinde veya aynı kaynak dosya yolunda olamaz. Kaynak `running` ise fail-fast, `success/partial` gibi sabit snapshot'ta durum uyarısı kayıtlıdır.
- `scripts/diagnose_merge.py::build_parser() -> argparse.ArgumentParser`; `main(argv: Sequence[str] | None = None) -> int`. CLI: `--config config.toml --period 2026-08 --dataset production|consumption|irregularity --summary-run-id r-... --meter-run-id r-... [--output-dir LOCAL] [--sample-size 30] [--unmasked-sample]`. `--help` auth/EPYS gerektirmez. `output_root=None` iken `config.local_cache / "merge_diagnostics"`.
- Script `sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))` ile mevcut `scripts/check_approved_meter_effective_date.py` düzenine uyar. Yalnız local config okunur, `layout.ensure()`, `credentials_from_environment_or_prompt`, `TgtProvider`, `ApiClient` çağrısı **yok**.

- [ ] **Step 1 — Önce uçtan uca başarısız test yaz.** `test_cli_runs_only_on_saved_parquets` (geçerli iki test run'ı; JSON ve Parquet satır sayıları doğrulanır), `test_cli_never_calls_epys` (`requests.Session.request`/`ApiClient` monkeypatch ile çağrılırsa FAIL, konsolda parola sorulmaz), `test_cli_rejects_output_inside_common_root`, `test_cli_rejects_cross_period_runs`, `test_cli_does_not_create_shared_root`, `test_cli_handles_missing_dataset_without_report`, `test_cli_reports_partial_run_warning`, `test_cli_malformed_period_or_bad_sample_count_exits_cleanly`, `test_cli_does_not_modify_source_or_manifest_hashes`.
- [ ] **Step 2 — Kırmızı testi doğrula.** `python -m pytest tests/test_merge_diagnostic_cli.py -q` → yeni CLI olmadığı için FAIL.
- [ ] **Step 3 — Orkestratör ve CLI uygula.** `RunCatalog` ile explicit run ID çöz; hem meter dataset fallback hem `[columns]` değişkenlerini kullan; argüman hata durumunda açık Türkçe mesaj ve exit code nonzero. Her komut çıktısında yalnız rapor dizini, toplam/eşleşmeyen özet satırı ve maskeli paylaşım uyarısı göster; tam ID veya gizli veri basma.
- [ ] **Step 4 — Uçtan uca ve önceki testleri tekrar çalıştır.** `python -m pytest tests/test_merge_diagnostic_cli.py tests/test_merge_diagnostic_sources.py tests/test_merge_diagnostic_baseline.py tests/test_merge_diagnostic_rules.py tests/test_merge_diagnostic_output.py tests/test_query_export.py -q` → PASS.
- [ ] **Step 5 — Commit.** `git add src/lum_app/storage/merge_diagnostics.py scripts/diagnose_merge.py tests/test_merge_diagnostic_cli.py && git commit -m "feat: run offline merge diagnostics from Windows CLI"`.

### Task 6: Windows kullanım rehberi, tüm testler ve teslim kapısı

**Files:**
- Create: `docs/merge-diagnostics.md`
- Modify: `README.md` (yalnızca kısa yönlendirme)
- Regression: `tests/` altındaki tüm mevcut testler

**Interfaces:**
- Kullanıcı için tam örnek (gerçek kimlikler kullanıcı bilgisayarında belirlenecek):

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_merge.py --config config.toml --period 2026-08 --dataset consumption --summary-run-id r-... --meter-run-id r-...
```

- Paylaşım talimatı: önce **`summary.json`** ve tercihen **maskeli `examples.csv`**; tam `unmatched_details.parquet` içinde sayaç kimlikleri bulunduğundan yalnız açıkça gerekli olursa ve kurumsal veri politikaları uygunsa paylaşılır. `config.toml`, TGT ve parola hiçbir zaman paylaşılmaz.

- [ ] **Step 1 — Kullanım rehberinin doğrulama ölçütlerini yaz.** `docs/merge-diagnostics.md` komutu, veri kaynaklarını seçme, çıktıları okuma, maskeli örnek, offline/no-write güvencesi, çoklu adayların kesin eşleşme olmadığı uyarısı, 1M+ satırda yerel disk alanı gereksinimi ve hata durumunda yeniden çalıştırmayı açıkça anlatır.
- [ ] **Step 2 — Tüm testleri ve kalite kontrollerini çalıştır.** `python -m pytest -q`; `python -m ruff check src/lum_app/storage/query.py src/lum_app/storage/merge_diagnostics.py src/lum_app/storage/merge_diagnostic_rules.py src/lum_app/storage/merge_diagnostic_output.py scripts/diagnose_merge.py tests/test_merge_diagnostic_*.py` (ruff kurulu değilse lint 'çalıştırılamadı' olarak raporlanır); `python scripts/diagnose_merge.py --help`. Beklenen: mevcut regresyonlar dahil PASS, yardım çıktısı API girişi istemez.
- [ ] **Step 3 — Yerel, büyük veri dumansı testi.** Sentetik 100k+ özet satırını çok parçalı Parquet'te oluştur; rapordaki `detail_rows` tam eşleşmeyen satır sayısına eşit, belleğe toplu satır alımı yok, source/manifest hash'leri aynı. Kullanıcı şirket verisine erişim olmadan çalışır.
- [ ] **Step 4 — İnceleme ve sürüm sınırı.** Kod farkının üçüncü ekran join'ini, API, ETL, `config.toml` ve geçmiş verileri değiştirmediğini tekrar kontrol et. `CHANGELOG.md` içine E0 tanı aracı eklenir; sürümleme proje pratiğine göre yapılır. Windows canlı çekim yapılmaz; kullanıcıya test çıktılarıyla teslim edilir.
- [ ] **Step 5 — Commit.** `git add docs/merge-diagnostics.md README.md CHANGELOG.md && git commit -m "docs: describe offline merge diagnostic workflow"`.

## Plan Sonrası / Kapsam Dışı

- E0 **hata düzeltmesi değildir**; gerçek kullanıcı `summary.json` ve maskeli `examples.csv` çıktısını paylaşınca neden dağılımı yorumlanır; ardından gerekiyorsa ayrı E1 düzeltme tasarım/testi hazırlanır.
- Üçüncü ekrana buton eklenmesi, şimdilik CLI aracıyla doğrulama tamamlanana kadar ertelenir. UI entegrasyonu E0 kabulünden sonra bağımsız iş olabilir.
- A (tarih), B (durdur/sil), C (sözlük), D (raporlama) için ayrı alt proje planları çıkarılır; E0 planı onların üretim koduna müdahale etmez.

## Plan Öz Denetimi

- **Kapsam:** Spec 7.1 (girdiler) → Task 1/5; 7.1 (birebir join + istatistik) → Task 2; 7.1 (hipotezler) → Task 3; 7.2 (çıktılar, maskeler, CLI) → Task 4/5; 7.3 (kanıta dayalı bug fix) → kapsam dışı E1; 10 (offline kabul) → Task 6.
- **Önemli riskler:** `merged_source` predicate değişmezliği Task 2 regresyon testinde; yanlış otomatik join Task 3 belirsizlik testinde; büyük detayı RAM'e almak Task 4/6 akış testinde; ağ/kaynak mutasyonu Task 5 uçtan uca testinde.
- **Bağımlılık sırası:** Task 1 kaynak sözleşmesi → Task 2 baseline SQL → Task 3 hipotez SQL → Task 4 çıktı → Task 5 CLI entegrasyonu → Task 6 teslim/doğrulama.
