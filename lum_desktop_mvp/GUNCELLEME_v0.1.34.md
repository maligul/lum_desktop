# LÜM v0.1.34 — P2a: Onaylı Sayaç katalog donması

17.11.2026

## Kanıt ve kapsam

Kullanıcının 12:02:21 ve 12:04:29 watchdog kayıtlarında ana Qt thread'i
ApprovedMeterPage.reload / _reload_snapshots -> RunCatalog.list_runs ->
_read_all_runs -> read_json içinde bekliyordu. İlk kayıt ekran açılışı,
ikincisi dönem seçimi sırasında oluştu.

Bu sürüm P2'nin katalog aşamasını düzeltir. Filtre değerleri sorgusunun
şema/lease beklemesi, diğer ekranların katalog akışları ve Çöp Kutusu
performansı bu teslimde çözülmüş sayılmaz. Fiziksel SMB okuma süresinin
kısaldığı iddia edilmez: tarama arka planda sürer ve geçen süre gösterilir.

## Değişiklikler

- Onaylı Sayaç ekranında tüm görünür çekimler tek arka plan taramasıyla alınır.
- Dönem/çekim/görünüm seçimi bellekte yapılır; her seçimde manifest taranmaz.
- Çekimleri Yenile düğmesi ve yükleme sırasında geçen süre gösterilir.
- Aynı anda en fazla bir katalog taraması vardır. Yenileme istekleri birleştirilir;
  eski sonuç/hata yeni isteğin ekranını değiştirmez.
- Ekrana geri dönüldüğünde yenileme arka planda yapılır; ana thread'de SMB epoch
  kontrolü yapılmaz. Diğer kullanıcıların değişiklikleri yenilemede görünür.
- Seçilen dönem, Run ID ve açıkça seçilmiş ham görünüm mümkünse korunur.
- İşçiye gitmeden önce Onaylı Sayaç kaynak seçimleri sabitlenir. İşçi Qt
  kontrollerini okumaz. Gerçek kaynak manifestleri okuma kilidi altında yeniden
  doğrulanır; silinen kaynaklar sorgulanmaz.
- EPYS istekleri, normalizasyon hesabı, kayıtlı ham/normalize dosyalar,
  dosya sahipliği ve Çöp Kutusu kilit kuralları değiştirilmedi.

## Kurulum

1. Uygulamayı kapatın. Mevcut kaynak kodu klasörünüzün kopyasını saklayın.
2. ZIP içindeki lum_desktop_mvp klasörünü mevcut proje klasörünüzle birleştirin;
   aynı adlı kaynak/test/doküman dosyalarını değiştirin.
3. Mevcut .venv ve config.toml korunur; ZIP bunları içermez.
   Ortak LUM_DB klasörüne bu paketi çıkarmayın.
4. Ek paket kurulumu gerekmiyor. Normalizasyon onarımını tekrar çalıştırmayın.

## Windows doğrulaması (proje ana klasöründe)

```powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest tests\test_approved_meter_async_catalog_qt.py tests\test_approved_meter_page_view.py tests\test_run_labels.py tests\test_explorer_read_lease_qt.py tests\test_main_window_lazy_trash_refresh_qt.py tests\test_version_metadata.py tests\test_meter_normalized_short_paths.py tests\test_meter_normalization_win206_offline.py tests\test_meter_normalization_win206_integration.py tests\test_approved_meter_staging_integration.py tests\test_meter_processing.py tests\test_meter_normalization_resume.py -q -rs
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe -m lum_app.desktop.app --config .\config.toml
```

Beklenen: ilgili 37 test geçer. Windows/Python 3.14 üzerinde ayrıca doğrulayın.
Onaylı Sayaç ekranına girin: liste okunurken pencere yanıt vermeli ve süre
artmalıdır. Liste dolunca Ekim/Eylül dönemlerini değiştirin. Ham/normalize
görünümleri kontrol edin; Çekimleri Yenile sonrasında seçimin korunduğunu
ve Sorgula/Excel çıktısının seçilen kaynağa ait olduğunu doğrulayın.

Önceden kurulu scripts/watch_lum_ui.py varsa uygulamayı onunla açıp aynı
iki adımı tekrarlayabilirsiniz. Bu ayrı teşhis scripti bu tam pakette yoktur;
mevcut dosyanızı silmeyin. Yeni takılma izleri farklı bekleme noktalarını
ayırt etmek için gereklidir.

## Geliştirme doğrulaması ve sınırları

Linux / Python 3.12 / PySide6 6.10.2 / DuckDB 1.5.6 / PyArrow 21.
- Yeni ilk dört test düzeltme öncesinde başarısız oldu (UI'de okuma, eski
  sonuç/hata, kaynak seçimini sabitleme); düzeltme sonrası geçti.
- Yeni 8 Qt/gerçek Parquet testi dahil ilgili küme: 37 geçti (9,05 sn).
- Tam küme: 386 geçti, 4 başarısız, 1 atlandı (18,17 sn).
- Aşağıdaki dört hata değişiklik yapılmamış v0.1.33.post1 paketinde de
  yeniden üretildi; tam küme yeşil değildir. Bu teslimde kapsam dışı tutuldu:
  1. tests/test_data_management_stop_qt.py::test_invalid_resume_rejected_before_worker_starts
     Eski test senkron reddetme bekliyor; iş worker'a veriliyor.
  2. tests/test_merge_diagnostic_cli.py::test_cli_does_not_create_shared_root
     Salt okunur teşhis başarısızlığında ortak kök oluşuyor; ayrıca incelenmeli.
  3. tests/test_meter_refresh_selection.py::test_meter_refresh_selection_controls_resume[missing-old-run]
     Test old-run beklerken resume_run_id None geliyor; ayrıca incelenmeli.
  4. tests/test_run_store_catalog.py::test_run_store_and_catalog
     Batch silindikten sonra eski test A ID'sini bekliyor; mevcut doğrulama boş küme veriyor.
- İlk PySide6 6.12 test ortamında orijinal ve değiştirilmiş paketlerin test
  kapanışlarında aralıklı native Qt çökmesi görüldü. Nihai ilgili ve tam
  testler PySide6 6.10.2 ile normal süreç çıkışı verdi (tam küme yukarıdaki
  dört assertion nedeniyle exit 1). Ürün bağımlılık aralığı değiştirilmedi.
- Canlı EPYS veya kurumsal SMB kullanılmadı. Kullanıcı ortamındaki bekleme
  süresi ve arayüz davranışı Windows kabulüyle doğrulanmalıdır.

## Sonraki işler

P2b: filtre şema/lease ve DISTINCT beklemeleri, eski arama sonuçları ve iptal.
P3: Çöp Kutusu performansı; sahiplik ve kilit kontrolleri korunarak.
P4: Windows/SMB önce-sonra kabulü.
Ardından D1 -> D2 -> D2.5 -> D3 raporlama yolu.
Yukarıdaki dört genel test bulgusu ayrı doğruluk/test bakımı işidir.
