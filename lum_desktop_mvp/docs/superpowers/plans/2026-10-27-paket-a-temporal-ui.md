# Paket A — Tarih, Çekim Etiketleri ve Takvim Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** LÜM Desktop v0.1.26.post1 arayüzünde tarih/saatleri Türkçe biçimde göster, çekimleri okunabilir etiketlerle seçtir, Veri Yönetimi dönemini takvimle belirlet; teknik veriler, servis istekleri ve ETL davranışı aynı kalsın.

**Architecture:** Qt'den bağımsız bir merkezi tarih/etiket formatlayıcı oluştur. `RunInfo`, combo yardımcıları, `PageTableModel` ve `ExcelExporter` bu katmanı yeniden kullanacak; `DataManagementPage` yalnız seçilen Qt tarihinden orijinal `YYYY-MM` dönemini üretecek. Filtreleme/sıralama SQL'i, manifestler, `run_id`, Parquet şemaları ve EPYS payload kodu değişmeyecek.

**Tech Stack:** Python 3.12–3.14 (kullanıcı: 3.14), PySide6 6.10+, DuckDB 1.5+, XlsxWriter 3.2+, pytest 8+; Windows 10/11 kurumsal ortamı, Europe/Istanbul.

**Spec:** `docs/superpowers/specs/2026-10-12-lum-user-experience-data-governance-reporting-design.md`, özellikle bölüm 1, 3, 8 ve 10. Tasarım, kullanıcı tarafından onaylandı. Bu planın baz aldığı sürüm `LUM_Desktop_MVP_v0.1.26_post1_SQLite_TestFix.zip` (v0.1.26.post1); EIC/versiyon kurtarma ve normalizasyon düzeltmeleri korunacak.

## Global Constraints

- Saat içeren tarih `gg.aa.yyyy - ss.dd` (örnek: `24.09.2026 - 14.09`), salt tarih `gg.aa.yyyy` (`01.09.2026`).
- Teknik `run_id`, manifest `extracted_at`/`started_at` ve `period`, Parquet içeriği, EPYS URL/payload ve `normalize_period` sözleşmesi **değişmez**. Servise `2026-09` gibi `YYYY-MM` gönderilir.
- Bilinen timezone içeren tarih `Europe/Istanbul`'a dönüştürülür. Naive zaman damgasına gizlice timezone ataması yapılmaz; olduğu gibi gösterilir.
- Geçersiz/tanınmayan tarih metni saklanır/gösterilir; `NULL` için boş gösterim korunur. `YYYY-MM` dönem kodu tam tarih varsayılmaz.
- Her iki çekim aynı dakikadaysa seçim listesinde kısa `run_id` eki bulunur; combo `currentData()` her durumda **tam teknik kimliği** döndürür ve tam kimlik kopyalanabilir.
- Şema temelli görünüm; sütun, filtre ve kaynak değerlerinin veri tipi/kimliği değiştirilmez. Geniş Excel aktarımında mevcut `fetchmany(10_000)` streaming ve atomik dosya değiştirme kalır.
- Yalnız Paket A: durdurma, çöp kutusu, sütun sözlüğü, rapor motoru, yeni servis çekimi/normalizasyon davranışı kapsam dışı.
- Testler Windows'ta `QT_QPA_PLATFORM=offscreen` ile de çalışabilmeli; canlı EPYS/CAS kullanmamalı.

## Review Focus

1. `2026-09` veya sayaç kimliği gibi sıradan metinler yanlışlıkla tarihe çevrilmez; Task 1/4/5 testleri bunu kapsar.
2. `Z`, `+00:00`, `+03:00` offsetleri doğru İstanbul saatine çevrilir; timezone'suz kaynak saatine yanlış kayma uygulanmaz; Task 1/4/5.
3. Aynı dakika içinde iki farklı çekim her ekranda ayırt edilir; etiketlerde çakışma `run_id` seçim/filtreye yansımaz; Task 2.
4. Takvimde farklı bir gün seçmek yalnız aynı ay/yıl bilgisini pipeline'a iletir, servis dönem formatını değiştirmez; Task 3.
5. Excel yerel tarih/saat görüntüsü sağlar; sayısal değerler ve kaynak zaman değerleri bozulmaz, aware datetime XlsxWriter'a timezone ile verilmez; Task 5.

---

## File Map

| File | Responsibility |
|---|---|
| **Create** `src/lum_app/temporal.py` | Qt'siz tarih ayrıştırma/sunum, sütun temporal belirleme, takvim dönemi, Run ID tarihine geri dönüş; Excel için temporal değer çözümleme |
| **Create** `tests/test_temporal_presentation.py` | Tam saat, salt tarih, UTC/naive, bozuk metin, alan/şema ayrımı |
| **Modify** `src/lum_app/storage/catalog.py` | `RunInfo.label` biçimi; kronolojik katalog sıralaması korunur |
| **Create** `src/lum_app/desktop/run_labels.py` | Aynı dakika etiketlerinde ayırt edici ek, QComboBox tooltip/kopyalama bağlam menüsü, `run_id` UserRole değişmezliği |
| **Modify** `src/lum_app/desktop/screens/{monthly_summary,approved_meter,merged,hourly_detail,errors}.py` | Tüm çekim listeleri ortak gösterim yardımcılarını kullanır |
| **Modify** `src/lum_app/desktop/screens/data_management.py` | QDateEdit takvim, Türkçe yerel ay/gün adları, yıl/ay seçiminden `YYYY-MM` üretimi |
| **Modify** `tests/test_meter_refresh_selection.py` | Eski `QLineEdit.setText` yerine QDateEdit ile aynı `YYYY-MM` testi |
| **Modify** `src/lum_app/desktop/table_model.py` | Sütun metadata'sına göre kullanıcı görünen değer; ham değer sıralama/filtre için saklı |
| **Modify** `src/lum_app/storage/export.py` | Streaming Excel, yerel görünümlü tarih/saat biçimi, sayı/tarih türü koruması |
| **Create** `tests/test_run_labels.py`, `tests/test_management_calendar.py`, `tests/test_table_temporal.py`, `tests/test_export_temporal.py` | Kapsamlı birim/Qt/Excel regresyonları |
| **Modify** `README.md`, `CHANGELOG.md` | Paketin amacı, Windows doğrulama komutu, sürüm notu |

### Task 1: Ortak tarih dönüştürme ve alan tanıma

**Files:** Create `src/lum_app/temporal.py`, `tests/test_temporal_presentation.py`.

**Interfaces:**
- Produce: `parse_temporal(value: object, *, column_name: str = "", data_type: str = "") -> date | datetime | None` — geçerli *tarih alanını* tespit eder; timezone-aware datetime değerini `Europe/Istanbul` saatine dönüştürür, naive datetime değerini değiştirmez; bilinmeyen/bozuk giriş `None`; `YYYY-MM` tek başına tarih sayılmaz. `summary__`/`meter__` önekleri temel sütun adı için temizlenir; `version` alanı ISO timestamp ise tanınır.
- Produce: `format_temporal(value: object, *, column_name: str = "", data_type: str = "") -> str | None` — temporal değer ise İstanbul'da `dd.MM.yyyy - HH.mm` veya `dd.MM.yyyy`, değilse `None`. Naive datetime değerine timezone eklemez.
- Produce: `period_from_calendar(year: int, month: int) -> str` — mevcut `normalize_period` ile `YYYY-MM` doğrular.
- Produce: `format_run_time(extracted_at: str, run_id: str) -> str` ve `run_minute_key(extracted_at: str, run_id: str) -> str` — ISO manifest zamanını tercih eder; eksikse yalnız `r-YYYYMMDDTHHMMSS-...` pattern'iyle Run ID'den görüntüleme zamanı alır. Kimlik değişmez.

- [ ] **Step 1: Failing tests yaz:** `2026-09-24T11:09:00Z` → `24.09.2026 - 14.09`; `2026-09-24T14:09:00+03:00` → aynı; `datetime(2026,9,24,14,9)` → aynı; `date(2026,9,1)` → `01.09.2026`; `2026-09` ve `meterId='2026-09-01'` → `None`; `effectiveDate='2026-09-01'` → salt tarih; `effectiveDate='bad'` → `None`; `meter__effectiveDateStart` ISO → saatli; geçersiz ay `period_from_calendar(2026,13)` hata; `period_from_calendar(2026,9)` → `'2026-09'`; `r-20260924T140930-e2d4128c` fallback → `24.09.2026 - 14.09`.
- [ ] **Step 2: RED:** `python -m pytest tests/test_temporal_presentation.py -q` → fonksiyon/modül eksikliği nedeniyle FAIL.
- [ ] **Step 3: GREEN:** Yalnız belirtilen 4 fonksiyonu yaz, `date` ve `datetime` ayrımını `datetime` önce kontrol ederek yap. ISO `Z` destekle; `datetime.fromisoformat`; `ZoneInfo('Europe/Istanbul')`; dönüşümü `parse_temporal` içinde tek kez yap, `format_temporal` yalnız bu değeri biçimlesin; `data_type` için `DATE`, `TIMESTAMP`, `TIMESTAMPTZ`; bilinen alan isimleri/önekleri dışında serbest text parse etme. Run ID regex ve bozuk değer fallback'i güvenli olsun.
- [ ] **Step 4: Verify:** Aynı pytest komutu PASS; ardından `python -m pytest tests/test_config.py tests/test_python_compat.py -q` mevcut testler PASS.
- [ ] **Step 5: Commit:** `git add src/lum_app/temporal.py tests/test_temporal_presentation.py && git commit -m "feat(ui): centralize Turkish datetime formatting"`.

### Task 2: Run seçimlerinde okunabilir etiket, çakışma çözümü, teknik ID kopyalama

**Files:** Modify `src/lum_app/storage/catalog.py:45-53`, `src/lum_app/desktop/screens/{monthly_summary,approved_meter,merged,hourly_detail,errors}.py`; create `src/lum_app/desktop/run_labels.py`, `tests/test_run_labels.py`.

**Interfaces:**
- Consume: Task 1 `format_run_time`, `run_minute_key`.
- Produce: `labels_for_runs(runs: Sequence[RunInfo]) -> dict[str, str]` — durum metnini koruyan etiket, yalnız aynı dakika çakışan run'lara `· <run_id[-8:]>` ekler; örn. `24.09.2026 - 14.09 · e2d4128c — Tamamlandı`.
- Produce: `add_run_item(combo: QComboBox, run: RunInfo, *, label: str) -> None` — `combo.addItem(label, run.run_id)` ve `Qt.ToolTipRole=run.run_id`; gerekirse mevcut özel suffix (ham satır/hata adedi) çağıranda eklenebilir.
- Produce: `enable_run_id_copy_menu(combo: QComboBox) -> None` — seçili `currentData()` üzerinden tam ID'yi panoya kopyala; kullanıcı adı/şifre erişimi yok.

- [ ] **Step 1: Failing tests:** Aynı dakikadaki `r-20260924T140930-e2d4128c` ve `r-20260924T140945-7aa91b0f` ayrı görünen etiketlere sahip; farklı dakikalar ek almıyor; eksik/bozuk `extracted_at` güvenli; `status=failed` metni korunur. `QComboBox.currentData()` teknik ID'dir; tooltip tam ID'dir; copy aksiyonu tam ID'yi panoya taşır. Her ekranın selector'ünde aynı politika (en az Monthly ve Merged için Qt testi; Approved Meter, Hourly ve Errors için yeniden doldurma kapsamı).
- [ ] **Step 2: RED:** `python -m pytest tests/test_run_labels.py -q` → FAIL.
- [ ] **Step 3: GREEN:** `RunInfo.label` ortak formatlayıcıyı kullansın. Combo dolduran 5 ekranı `labels_for_runs` ile güncelle; mevcut satır adedi ve hata sayısı eklentileri saklansın. Teknik ID yalnız UserRole/copy tooltip'te; Veri Yönetimi teknik loglarında ID bulunması hata tanılama için korunabilir.
- [ ] **Step 4: Verify:** `python -m pytest tests/test_run_labels.py tests/test_run_store_catalog.py tests/test_approved_meter_page_view.py -q` → PASS; katalog run sıralaması kronolojik ve seçili teknik `run_id` aynı (eski testlerle doğrula).
- [ ] **Step 5: Commit:** `git add src/lum_app/storage/catalog.py src/lum_app/desktop/run_labels.py src/lum_app/desktop/screens tests/test_run_labels.py && git commit -m "feat(ui): label and copy run IDs without changing identity"`.

### Task 3: Veri Yönetimi için Türkçe takvim ve servis dönemi değişmezliği

**Files:** Modify `src/lum_app/desktop/screens/data_management.py:58-79,115-121`; create `tests/test_management_calendar.py`; modify `tests/test_meter_refresh_selection.py:1-20`.

**Interfaces:** Consume Task 1 `period_from_calendar`; `DataManagementPage.period_edit` artık Qt `QDateEdit`; mevcut ETL `.run(period, ...)` çağrıları değişmez.

- [ ] **Step 1: Failing tests:** Takvim popup var (`calendarPopup()` doğru), `displayFormat()` `dd.MM.yyyy`, widget + popup Türkçe locale; 01.09.2026 ve 28.09.2026 aynı `'2026-09'` üretir; 31.08.2026 `'2026-08'` üretir. Mock `MonthlySummaryPipeline.run` ve `ApprovedMeterPipeline.run` değerlerini yakala; `start()` ile eski `YYYY-MM` string'leri aynen iletilir. Mevcut `tests/test_meter_refresh_selection.py` testini QDate üzerinden uyumlu hale getir; `full`/`missing` davranışı korunur.
- [ ] **Step 2: RED:** `python -m pytest tests/test_management_calendar.py tests/test_meter_refresh_selection.py -q` → yeni testler beklendiği gibi FAIL.
- [ ] **Step 3: GREEN:** `QDateEdit` + `setCalendarPopup(True)` + Türkçe `QLocale`; `QDate(now.year, now.month, now.day)` İstanbul saatinden seçilsin; `start()` için `period_from_calendar(self.period_edit.date().year(), self.period_edit.date().month())`. Form etiketini `Dönem tarihi:` yap. `normalize_period` ve servis payload'a dokunma.
- [ ] **Step 4: Verify:** Aynı pytest komutu PASS; `python -m pytest tests/test_desktop_state.py -q` PASS.
- [ ] **Step 5: Commit:** `git add src/lum_app/desktop/screens/data_management.py tests/test_management_calendar.py tests/test_meter_refresh_selection.py && git commit -m "feat(ui): choose source period via Turkish calendar"`.

### Task 4: Tablo tarih/saat gösterimi; ham değer ve sorgu davranışı koruması

**Files:** Modify `src/lum_app/desktop/table_model.py:12-20,46-55`; create `tests/test_table_temporal.py`.

**Interfaces:** Consume Task 1 `format_temporal`; `PageTableModel` model rolleri `Qt.DisplayRole` (görünüm), `Qt.ToolTipRole` (özgün ISO), `Qt.UserRole` (özgün Python değer) ayrılır. Mevcut `display_value(value)` eski imzası, tarihle ilgisiz nesneler için geriye uyumlu tutulur.

- [ ] **Step 1: Failing tests:** `PageResult`/`ColumnInfo` ile `TIMESTAMP`, `DATE`, `VARCHAR` + `effectiveDateStart`/`_lum_extracted_at`/`summary__version` örnekleri doğru Türkçe biçimde; `meterId='2026-09-01'` ve `_lum_period='2026-09'` aynı kalır; bilinmeyen ISO olmayan text aynı kalır; `Qt.UserRole` ham timezone-aware datetime; `Qt.ToolTipRole` özgün ISO string; sayı hizalaması bozulmaz. Bağımsız filtre/DB sort kolonları `ColumnInfo.name` olarak kalır.
- [ ] **Step 2: RED:** `python -m pytest tests/test_table_temporal.py -q` → FAIL.
- [ ] **Step 3: GREEN:** `data()` için `ColumnInfo` al; `format_temporal` uygun olduğunda yalnız DisplayRole üzerinde uygula, tooltip kaynağı ISO/str olarak göster; hiç bir SQL/filter/sort path değiştirme.
- [ ] **Step 4: Verify:** `python -m pytest tests/test_table_temporal.py tests/test_desktop_state.py tests/test_query_export.py -q` PASS; `QTableView` sayfalama/sütun sırası korunur.
- [ ] **Step 5: Commit:** `git add src/lum_app/desktop/table_model.py tests/test_table_temporal.py && git commit -m "feat(ui): present temporal table cells in Turkish format"`.

### Task 5: Excel tarih gösterimi, atomik kayıt ve teslim dokümanı

**Files:** Modify `src/lum_app/storage/export.py:20-31,64-101`, `README.md`, `CHANGELOG.md`; create `tests/test_export_temporal.py`.

**Interfaces:** Consume Task 1 `parse_temporal` (aware değerleri önceden İstanbul saatine çevrilmiştir). `ExcelExporter.export(...) -> int` imzası değişmez. XlsxWriter formatları `dd.mm.yyyy` ve `dd.mm.yyyy" - "hh.mm`; Excel typed tarih/saatler serial/date olarak yazılır, timezone-aware değer İstanbul'a dönüştürülüp `tzinfo=None` yapıldıktan sonra yazılır. String ISO yalnız doğrulanmış zaman sütunlarında dönüştürülür; sıradan text ve sayı değişmez.

- [ ] **Step 1: Failing tests:** DuckDB source `SELECT` ile `DATE '2026-09-01'`, `TIMESTAMP '2026-09-01 13:02:00'`, ISO `_lum_extracted_at='2026-09-01T10:02:00+00:00'`, `_lum_period='2026-09'`, `meterId='2026-09-01'`, sayısal MWh sütunu. Export sonrası `openpyxl` (yalnız test geliştirme bağımlılığı; ürüne ekleme) ile tarih formatı, Excel içeriği `01.09.2026 - 13.02`, tarih `01.09.2026`, dönem ve kimlik stringleri, sayının aynı değerde kalması; iki sheet/streaming mevcut kontrat; geçersiz timestamp text ham kalır; yazma hatasında geçici dosya temizlenir. Eğer `openpyxl` kurulu değilse test için `zipfile`+XML ile xlsx hücre formatını incele; ürün bağımlılığı ekleme.
- [ ] **Step 2: RED:** `python -m pytest tests/test_export_temporal.py -q` → format henüz üretilmediği için FAIL.
- [ ] **Step 3: GREEN:** Workbook açılırken iki tekrar kullanılabilir `add_format({'num_format': ...})`; satır yazımında `ColumnInfo` bazlı temporal çözümleme ve `worksheet.write_datetime` ile zaman/gün biçimi; `Workbook(constant_memory=True)` ve mevcut `os.replace`/`fetchmany` aynen kalır. Teknik kaynaklar yalnız Excel gösteriminde dönüştürülür, SQL sorgusuna dokunulmaz.
- [ ] **Step 4: Verify:** `python -m pytest tests/test_export_temporal.py tests/test_query_export.py -q` PASS; `python -m pytest -q` tam suite PASS (ortam bağımlılıkları eksikse eksik modüller/failing testler raporlanır, başarı iddiasında bulunulmaz). `python -m compileall -q src scripts tests` PASS. Kullanıcı tarafında aynı ZIP Windows PySide6/Parquet smoke doğrulaması.
- [ ] **Step 5: Commit:** `git add src/lum_app/storage/export.py tests/test_export_temporal.py README.md CHANGELOG.md && git commit -m "feat(ui): export localized temporal values without mutating source"`.

## Final Acceptance / Packaging

- [ ] Beş görevin RED→GREEN çıktılarını ledger'a ve test raporuna kaydet; hiçbir görev canlı EPYS isteği yapmasın.
- [ ] Çekim listesi aynı dakika çakışması ve teknik `run_id` copy/selection testi, SQLite/DuckDB tablo tarihleri, Excel tarih/ham sayı testi, QDateEdit kaynak dönem testi geçti.
- [ ] Eski v0.1.26.post1'deki `summary_meter` fallback / son versiyon / normalizasyon testleri **halen yeşil**.
- [ ] Repo varsa feature branch üzerinde commit et; kaynak ZIP'te Git tarihi yoksa çalışmayı ayrı klasöre al, orijinali değiştirme ve repo commit'i varmış gibi davranma.
- [ ] Python 3.14 Windows komutları ve GUI adımlarıyla yeni sürümlü ZIP hazırla; kaynak manifest / Parquet dosyaları otomatik yeniden işlenmeyecek.
- [ ] Bir bağımsız reviewer mevcut değilse final incelemeyi `self-review` olarak açıkça etiketle; tamamlanma durumunu yalnız test kanıtının kapsadığı ölçüde belirt.

## Execution Handoff

Bu plan kullanıcıya inceleme için sunulur. Kullanıcının onayı sonrası daha önce seçilen **doğrudan geliştirme (native)** yöntemine uygun olarak `superpowers:executing-plans` ile TDD uygulanır. Kullanıcı planı henüz görmeden uygulama başlamaz.
