# Paket B2 — Çöp Kutusu / Geri Yükleme — v0.1.30

## Ön koşullar ve sınırlar

Bu sürüm, B1'in durdurma/devam etme davranışını korur ve **izole test kökünde**
kullanılmak üzere Çöp Kutusu özelliğini ekler. B1'in gerçek Windows/SMB
**Güvenli Durdur → Aynı Run ID ile Devam** kabulü, ayrıca B2'nin iki ayrı
bilgisayarlı SMB kabulü tamamlanana dek canlı ortak `LUM_DB` kökünde **Çöp
Kutusuna Taşı, Geri Yükle veya Kalıcı Sil kullanmayın**. İlgili veri
klasörünün eksiksiz, bağımsız bir yedeğini önce alın.

B2 kökü `config.toml` içindeki `common_root_dir` üzerinden belirler;
`config.toml` içindeki bu yol, hangi çekimlerin taşınacağını belirler.
**Test için ayrı bir `LUM_B2_TEST` dizinine işaret eden ayrı bir test
`config.toml` dosyası** kullanın; gerçek EPİAŞ ortak kökünü kullanmayın.
EPYS/CAS bağlantısı, test edilmiş mevcut çekimleri taşımak için gerekli
değildir. Eski v0.1.28/v0.1.29 ve B2'yi bilmeyen istemcilerin aynı köke
eşzamanlı yazmasına veya sorgulama yapmasına izin verilmemelidir.

Kalıcı silme, yalnız uygulamanın yönettiği verilere ait bir dosya silme
operasyonudur; diskten adli/kurtarılamaz silme veya yedeklerden silme
anlamına **gelmez**.

## Kullanım

1. **Veri Yönetimi** ekranında dönem ve işlem grubunu seçin. **Tamamlanmış
   çekimleri listele** butonuna basın; teknik Run ID'sini doğrulayın.
2. **Silme Önizlemesi** ile dosya sayısını, baytları, ortak veri kullanan
   diğer çekimleri ve bağımlı çekimleri inceleyin. Aktif/yazılan/okunan
   çekimler veya bozuk/belirsiz manifestler engellenir.
3. **Seçili Çekimi Çöp Kutusuna Taşı** işlemini ayrıca onaylayın. Başarı
   mesajından sonra çekim normal seçicilerden çıkar; ham Parquet ve
   manifest dosyaları ortak kökün `.trash/<trash_id>/` alanında korunur.
4. Sol menünün **Çöp Kutusu** ekranında isteğe bağlı **Listeyi Yenile**,
   **Seçili Çekimi Geri Yükle** ve **Yarım Kalan İşlemleri Kontrol Et**
   eylemleri bulunur. Geri yükleme, orijinal Run ID ve dosya baytlarını
   korur; orijinal hedefte çakışma varsa üzerine yazmaz.
5. **Seçili Çekimi Kalıcı Sil** yalnızca *kopya TEST çekimi* için denenmeli.
   Önce teknik Run ID bire bir yazılır, ardından ikinci onay verilir.
   Etkin okuma kilidi veya korunan başka çekim bağımlılığı varsa reddedilir.

Geri yükleme ve taşıma işlemleri kısa manifest/veri dizini yeniden
adlandırmalarıdır; `journal.json`, `_tombstones` ve `locks/trash-mutation.guard`
işlemlerin koordine edilmesi içindir. Ağ koparsa otomatik olarak
"tamamlandı" demek yerine işlemin günlüğü kalır. **Bu dosyaları asla elle
silip, taşımayın veya değiştirmeyin.** Yanlış bir işlem engellendiyse
başka bir dosyayı zorla silmek yerine hata günlüğünü inceleyin.

## Windows pytest (proje kökünde)

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_trash_inventory.py tests\test_run_use.py tests\test_trash_guard_thread.py tests\test_trash_transactions.py tests\test_trash_restore_purge.py tests\test_trash_screen_qt.py tests\test_explorer_read_lease_qt.py tests\test_source_run_read_lease_etl.py tests\test_merge_diagnostic_read_lease.py tests\test_catalog_snapshot_cache.py -q
Remove-Item Env:QT_QPA_PLATFORM
```

Bu testler `tmp_path` altında çalışma verisi oluşturur; `config.toml`
üzerinden üretim köküne yazmaz. Windows geliştirici ayrıcalığı kapalıysa
symlink senaryolarından bazıları yalnız `WinError 1314` için atlanabilir;
başka bir hata atlanmamalıdır. Ardından bağımsız `python -m pytest -q`
ile tam regresyonu da çalıştırın; çıktıdaki hata ve skip sayılarını
aynen saklayın.

## İki bilgisayarlı SMB kabulü — üretim öncesinde zorunlu

Test amaçlı, aynı paylaşımda **yalnız bu uygulama sürümü** kullanan iki
ayrı Windows bilgisayarıyla aşağıdakileri doğrulayın:

1. Küçük, tamamlanmış, başka run'a ait olmayan iki test çekimi oluşturun;
   bağımsız kopya yedeğini ve `SHA-256` dosya özetlerini saklayın. Üçüncü
   bir çekimin manifestinde ilk çekimin Parquet yoluna referans verin.
   İlk çekimin taşınması reddedilmelidir; dosya baytları değişmemelidir.
2. İkinci bilgisayarda test çekiminin sorgusu veya Excel dışa aktarımı
   çalışırken, birinci bilgisayardan taşıma girişimi yapın. **Okuma
   kilidi** taşıma işlemini reddetmelidir; çalışan ETL yazıcısına da
   müdahale edilmemelidir. Bilinmeyen veya uzak PID'li kilit asla
   otomatik devralınmamalıdır.
3. Bağımsız tamamlanmış, kullanılmayan bir test çekimini taşıyın; normal
   seçim listesinden kaybolduğunu, Çöp Kutusu'nda göründüğünü, diğer
   bilgisayarda önbellek yenilendiğinde artık seçilemediğini doğrulayın.
4. Çekimi geri yükleyin. **Orijinal Parquet ve manifest dosyalarının
   SHA-256 değerleri** yedekteki ile bire bir aynı olmalıdır. Geri
   yüklenen çekim iki bilgisayarda yeniden sorgulanabilmelidir.
5. Test kökünde orijinal hedef dizinini aynı adla yeniden oluşturup
   geri yüklemeyi deneyin; çakışma reddedilmeli, iki konumun içeriği
   korunmalıdır.
6. Ağ kopmasını *yalnız test paylaşımında* veri/manifest taşıma arasında
   simüle edin. Çöp Kutusu ekranından **Yarım Kalan İşlemleri Kontrol Et**
   ile doğrulayın; aynı çekim iki etkin kopyaya dönüşmemeli, kayıt
   sessizce yok olmamalıdır.
7. En son **yalnız yedeklenmiş kopya test çekiminde** yanlış Run ID ile
   kalıcı silmeyi reddettirin; doğru ID ve ikinci onayla silin, `.trash/audit`
   altındaki onay/tamamlanma kayıtlarını doğrulayın. Fiziksel üretim
   çekimlerini kesinlikle silmeyin.

## Sorunda geri dönüş

- Yeni operasyon başlatmayın. Devam eden çekimin B1 güvenli durma
  tamamlanmasını bekleyin; paralel masaüstü istemcilerini durdurun.
- İşlem `preparing`, `tombstoned`, `data_moved`, `manifest_moved`, `restoring`
  veya `purging` durumunda kaldıysa önce günlükleri yedekleyin; test
  kökünde **Yarım Kalan İşlemleri Kontrol Et** kullanın. `blocked` durumunda
  çakışma veya erişim engeli çözülmeden işlem zorlanmamalıdır.
- B1 sürümüne dönmek gerekiyorsa **önce B2'de taşınmış bütün çekimleri
  B2 ile geri yükleyin** ve normal manifest/dosya görünümünü doğrulayın;
  sonra tüm B2 istemcilerini kapatarak önceki güvenilir ZIP'e geçin.
- `config.toml`, paylaşılan `LUM_DB`, `.trash`, `locks` ve `manifests`
  klasörlerini körlemesine kopyalayıp canlı kökün üzerine yazmayın. Geri
  dönüşte açık bir yedek/kök planı kullanın.

## Kabul edilene kadar doğrulanmamış olanlar

B2 geliştirici konteynerinde PySide6, DuckDB, PyArrow ve gerçek Windows/SMB
ortamı bulunmadığından Qt ve veri bağlantı testleri bu ortamda
çalıştırılamamıştır. Yerel saf-Python testleri gerçek ağ bağlantısını,
Windows kilit davranışını veya Parquet verisinin sorgu sonucunu tek başına
kanıtlamaz. Bu nedenle B2 canlı veride etkinleştirilmemeli ve kalıcı silme
özelliği üretimde kullanılmamalıdır.
