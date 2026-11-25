# LÜM Desktop — Performans, Donma ve Veri Güvenilirliği Teşhis Planı

**Başlangıç:** v0.1.33; 11.11.2026. **Durum:** İlk aşama: ölçüm. Uygulama ETL ve arayüz kaynak kodları değiştirilmedi.

## Gözlemler ve doğrulanmış kod davranışı

1. Kullanıcı: 2026-10 onaylı sayaç çekiminde 8.736 / 8.736 grup isteği sonuçlandı, 83 tekil kurtarma ve 42 `isLastVersion=null` denemesi görüldü; normalizasyon hazırlık mesajından sonra `partial`, `error_count=1` ile bitti. Ana istek sayısının dolması **her sayacın başarılı** olduğunu ispat etmez.
2. `ApprovedMeterPipeline.run()` senkron olarak `_normalize_run()` metodunu çağırıp ardından `RunStore.finish()` ile çekimi bitirir. `partial` aktif arka plan işini değil, bitmiş çekimde en az bir kayıtlı hatayı ifade eder.
3. `_normalize_run()` girdi bölümlemesi ve bölüm işleme hatalarını `normalization_errors` olarak kaydedip türetilmiş veri neslini yayınlamadan dönebilir. Fakat `error_count=1` sadece normalizasyondan gelmek zorunda değildir; tekil EPYS sayaç isteği hatası da olabilir. Kesin neden için Run ID manifesti ve batch `outcomes` incelenmeli.
4. Normalize veri açılır menüde ancak seçili çekimin `approved_meter_normalized.rows > 0` değeri varsa listelenir (`meter_view_policy.available_meter_views`). Ekim 2026'da sadece ham görünüm olması bu koşulun sağlanmadığına işaret edebilir; rapor doğrular.
5. `ApprovedMeterPage.reload()` / `_reload_snapshots()` içinde `RunCatalog.periods/list_runs/get` **Qt ana thread** üzerinde çalışır; katalog ortak klasördeki birçok manifesti tarar. Mevcut 10 saniyelik önbellek soğuk ilk açılışı engellemez.
6. `ExplorerPage._load_filter_columns()` worker kullanır fakat `_request_suggestions()` içinde `run_read_lease` ve `engine.columns()` çağrısı **Qt ana thread** üzerindedir. `distinct_values()` worker'dadır fakat milyonlarca satırda `SELECT DISTINCT ... ORDER BY ... LIMIT` yine tüm Parquet parçalarını tarayabilir.
7. `TrashService.move_to_trash()` içindeki `build_deletion_inventory()` mevcut çekimin dosyalarını ve diğer saklanan manifestlerin referanslarını tarar; **0 ham satırlı** bir çekim bile bu kontrolün maliyetini taşır. Kontroller güvenlik amacıyla korunmalı, darboğaz için ölçüm yapılmalı.

## Teslim edilen tanılama araçları

- `scripts/diagnose_lum_health.py`: CAS/TGT veya EPYS isteği **yapmaz**; manifest, batch ve sınırlı hata Parquet okuması, katalog/SMB meta veri süresi ve yerel staging diskini raporlar. Opsiyonel filtre ve Çöp Kutusu envanteri kontrolleri **yalnızca okuma** yapar. Her alt test ayrı süreçte çalışır, `--probe-timeout` aşıldığında sonlandırılır. Verilerin kendisini veya filtre değerlerini rapora koymaz; hata mesajları maskeleme ile kırpılır.
- `scripts/watch_lum_ui.py`: v0.1.33'ün normal PySide6 ekranını aynı projeden çalıştırır; Qt event loop 5 saniyeyi aşkın süre cevap vermezse ilgili tüm Python iş parçacıklarının *stack* bilgisini yerel loga yazar. Uygulamayı başlatan ayrı bir tanılama başlatıcısıdır, diğer masaüstü kopyası kapalı olmalı. Ana uygulamanın kendi sorgu/lease/cache davranışları sürebilir; bu sırada veri çekimi, Çöp Kutusu'na taşıma veya kalıcı silme yapmayın.
- `tests/test_diagnose_lum_health.py`, `tests/test_watch_lum_ui.py`: araçların davranış doğrulaması.

## Windows: 1 — Ana rapor (ilk yapılacak test)

Mevcut `lum_desktop_mvp` dizininde PowerShell açın. ZIP içindeki `scripts/` ve `tests/` klasörlerini proje dizinine kopyalayın. Mevcut `config.toml`, `.venv`, `LUM_DB` ve kaynak ETL kodu **değiştirilmez**.

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_lum_health.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --include-parquet-errors --probe-timeout 30 --output-dir .\lum_health_reports\baseline
```

- Paylaşılması önerilen çıktı: `lum_health_reports\baseline\lum_health_report.md` ve `lum_health_report.json`.
- Raporlar sadece **yerel** dizine yazılır; otomatik hiçbir kurumsal ağ sunucusuna gönderilmez.
- Raporu göndermeden önce yolları ve hata mesajlarını gözden geçirin. Kullanıcı adı, parola, TGT, kurum içi hassas satırlar, IP/adres bilgileri varsa çıkarın.
- `status=timeout` bir teşhis bulgusudur. Dosya, lease veya kilit silmeyin. Gerekirse `--probe-timeout 60` ile yalnız sorunlu probu tekrar çalıştırırız.

## Windows: 2 — Filtre yanıt süresi (ilk rapor incelendikten sonra)

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_lum_health.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --only filter --filter-dataset approved_meter --filter-column "Okuma Tipi" --probe-timeout 60 --output-dir .\lum_health_reports\filter
```

Bu, gerçek Parquet'lerin `DESCRIBE` ve ardından ilgili sütun için **en fazla 10 değer döndüren** `SELECT DISTINCT` sorgusunun süresini ölçer. `LIMIT 10` I/O maliyetini garanti biçimde sınırlandırmaz; CPU/SMB yükü yaratabilir. Kullanıcıların yoğun çalıştığı zamanlarda veya çekim sürerken çalıştırmayın. Farklı sütun seçmek için `--filter-column meterId` verilebilir. Sütun yoksa `column_missing` olarak raporlanır.

## Windows: 3 — Boş çekimi Çöp Kutusu'na taşıma envanter maliyeti

Bilinen **boş çekim Run ID**'si ile, gerçek taşıma yapmadan envanter kontrolünün ne kadar sürdüğünü ölçebiliriz:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_lum_health.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --only trash --trash-run-id BURAYA_BOS_CEKIM_RUN_ID --probe-timeout 90 --output-dir .\lum_health_reports\trash
```

`--trash-run-id` yerine boş çekimin gerçek `r-...` kimliğini yazın. Bu işlem **silme/taşıma yapmaz**. `build_deletion_inventory` içinde güvenli sahiplik/ref kontrolü çalıştırdığı için ağ dosya sayısına bağlı olarak ağır olabilir. Envanterin başarısız olması halinde dosyaları silmeye çalışmayın.

## Windows: 4 — Gerçek arayüz donmasını yakalama (isteğe bağlı)

Mevcut LÜM penceresini kapatın, ardından aşağıdaki başlatıcı ile uygulamayı açın:

```powershell
.\.venv\Scripts\python.exe scripts\watch_lum_ui.py --config .\config.toml --stall-seconds 5 --output-dir .\lum_health_reports\ui
```

Uygulamada **yalnızca görüntüleme** yapın: Onaylı Sayaç → Ekim 2026 → Ham servis kayıtları → Filtre alanı → Değerleri Listele. Takılma olursa `lum_health_reports\ui\lum_ui_stall_traces.txt` içine iş parçacığı stack izleri gelir. Bu dosya Windows kullanıcı/proje klasörlerini içerebilir: paylaşmadan önce kontrol edip gerekiyorsa anonimleştirin. Parola ve TGT değişkenleri stack izinde yazdırılmaz ama her log kişisel/kurumsal veri bakımından gözden geçirilmelidir.

## Değerlendirme matrisi (kanıt → müdahale)

| Gözlem | Teşhis sinyali | Sonraki TDD değişikliği |
|---|---|---|
| Normalizasyon görünümü yok | `normalization.state=not_published`, `normalization_errors.error` | Hata türüne göre DuckDB bölümleme, disk limiti, path/izin veya veri şeması düzeltmesi; kısmi neslin yayınlanmaması korunur |
| Filtre alanları geç geliyor | `catalog.json_read_seconds`, UI stack `RunCatalog.list_runs` | UI dışı asenkron dönem/çekim yükleme, TTL ve manifest indeksleme |
| Filtre değerleri gelmiyor | `filter.schema_seconds`, `filter.distinct_seconds`, UI stack | Şema/lease kontrolünü işçiye taşıma, isteğe bağlı arama, kolon bazlı daraltma, sorgu iptal ve zaman aşımı |
| Boş çekim silme yavaş | `trash.seconds`, `catalog` örnek sayısı, boş run klasör dosya sayısı | Referans/bağımlılık indeksini güvenli revizyonlarla oluşturma; mevcut fail-closed kontrol ve çift kilit korunur |
| Kullanıcı donma görüyor | 5 s üzeri UI stack kaydı | Ana thread'deki ilgili I/O'yu arka plana taşıma; stack ile RED→GREEN Qt testi |

## Aşamalı uygulama (Paket D duraklatıldı)

**P0 — Kanıt topla:** 2026-10 Run ID, hata sebebi, normalized yayın durumu, katalog/SMB latency, filtre sorgusu ve Çöp Kutusu envanteri; kişisel veri içermeyen başlangıç raporu.

**P1 — Kritik veri doğruluğu:** Normalizasyon başarısızlığına özel RED→GREEN test, veri kaybetmeden aynı Run ID güvenli devam / tekrar normalizasyon davranışı; hata mesajı ve durum ayrı alanlarda gösterilir.

**P2 — UI performansı:** Onaylı Sayaç dönem/çekim listeleri, filtre şeması ve DISTINCT işlerini ana Qt thread'inden ayır. Her işte `işlem`, `başlangıç`, `son güncelleme`, `geçen süre`, `hata`, `iptal` durumları; stale cevaplar eski ekranı değiştiremez.

**P3 — Çöp Kutusu:** Mevcut veri sahipliği, manifest ve lease korumaları **asla kaldırılmadan** indeks/önbellek veya değişim odaklı tarama ve ağ çağrısı sayısını azalt; süresi ve taradığı manifest sayısını göster.

**P4 — Windows ve SMB kabul testi:** Önce/sonra soğuk/sıcak ekran açılışı, filtre değerleri, boş run envanteri ve normalizasyon doğruluğu. Gerçek EPYS çağrısı gerekiyorsa ayrıca küçük, oranı kontrollü QA/PROD profilinde; varsayılan tanılama **hiçbir canlı EPYS isteği göndermez**.

**Başarı ölçütleri:** `partial` çekimin nedeni ve normalizasyon yayımlama durumu kullanıcıya açık olmalı; GUI ana thread blokları somut olarak azaltılmalı; normalizasyon verisi kaybedilmemeli; ortalama ve kötü durum süreleri Windows ölçümünde karşılaştırılmalı. Yanlış veri, hata yutma veya silme güvenliği zayıflatması performans kazancı sayılmaz.
