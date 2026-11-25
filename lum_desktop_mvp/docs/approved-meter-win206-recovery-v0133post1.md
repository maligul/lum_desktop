# LÜM v0.1.33.post1 — Onaylı Sayaç WinError 206 onarım rehberi

## Teşhis ve kapsam

12 Kasım 2026 read-only teşhisi: `r-20261111T161353-8afdc0b6`, 2026-10, `partial`, hata 1; ham 86.251 satır / 9 Parquet, normalize 0. Batch sonuçlarında `normalization_errors: error 1` ve hata dosyasında `approved_meter_normalization: [WinError 206] Dosya adı veya uzantısı çok uzun` bulunuyor. `request_error_count=0`. **Normalizasyon yayımlanmamış, arka planda devam etmiyor.**

Eski fiziksel normalize hedef yolu `.../approved_meter_normalized/generation=<32 hex>/part-0000.parquet` çok derin bir UNC kökü üzerinde klasik Windows MAX_PATH sınırını aşıyor (örnek ortamdaki kök üzerinden yaklaşık 266 karakter). Yeni dosyalar `.../_n/<32 hex>/p0000.parquet` olarak yazılıyor. **Sadece fiziksel dosya yolu değişir**; manifestin veri seti adı `approved_meter_normalized`, nesil kimliği ve ham Parquet korunur. Eski geçerli dosyalar/nesillerin okunması etkilenmez.

Ayrıca ilk başarısızlıkta oluşturulmuş `normalization_errors` sonucu, başarılı yeni nesil yayımlandıktan sonra `resolved_by_generation` bilgili bir `success` sonucu ile giderilir; eski `errors` Parquet satırı denetim izi olarak durur. Onarım sırasında tekrar hata olursa normalizasyon yayınlanmaz, durum `partial` ve hata kaydı korunur.

## Yapılması gerekenler

1. **Önce ayrı bir TEST kökünde uygulama ve testleri doğrulayın.** Onaylı sayaç çekimi veya normalizasyon aktifken dosya ve kod değiştirmeyin. `config.toml`, `.venv`, ortak Parquet dosyalarını değiştirmeyin.
2. Kodu ayrı bir klasördeki v0.1.33.post1 paketiyle veya küçük düzeltme ZIP'iyle güncelleyin. Çalışan uygulamayı kapatın. Kaynak kodları güncellerken `.venv` ve `config.toml` üzerine yazmayın.
3. Windows PowerShell'de aşağıdaki **EPYS isteği yapmayan** testleri çalıştırın.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_meter_normalized_short_paths.py tests\test_meter_normalization_win206_offline.py tests\test_meter_normalization_win206_integration.py tests\test_approved_meter_staging_integration.py tests\test_meter_processing.py tests\test_meter_normalization_resume.py -q -rs
Remove-Item Env:QT_QPA_PLATFORM
```

4. Sorunlu Run ID'nin **salt-okunur onarım önizlemesi**:

```powershell
.\.venv\Scripts\python.exe scripts\retry_approved_meter_normalization.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6
```

Bu komut tam veri yolu yerine yalnızca yolun uzunluğunu, ham satır/dosya sayısını ve işlemin EPYS'ye bağlanmayacağını gösterir. **`--execute` yoksa hiçbir ortak dosyaya yazmaz.** Çıktının 86.251 satır ve 9 Parquet ile uyuştuğunu doğrulayın. Farklıysa **devam etmeyin**.

5. Windows testleri geçtikten, diğer uygulama/çekim kopyaları kapatıldıktan ve TEST veri kökünde prova yaptıktan sonra, seçili Run ID üzerinde kontrollü onarım yapmak için aynı komutun sonuna **`--execute`** eklenebilir. Bu komut **ortak dosya köküne yeni normalize Parquet ve batch/manifest yazar**; açık bir işlem olduğundan kullanmadan önce ilgili Run ID manifestinin bir kopyasını yerel diske alın. Onarım başka bir çekim aynı dönem kilidini tutuyorsa başlamaz. Herhangi bir EPYS/TGT isteği göndermez.

```powershell
.\.venv\Scripts\python.exe scripts\retry_approved_meter_normalization.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --execute
```

6. Başarı kriteri: `Normalize nesil yayımlandı`, `normalize satır > 0`, `kalan hata: 0` (mevcut raporda request_error_count=0 olduğu için beklenir), aynı Run ID. Uygulamadaki Onaylı Sayaç ekranını kapatıp yeniden açarak **Normalize kayıtlar** veri türünü kontrol edin. Ham dosyaların satır sayısının 86.251 olarak kalması beklenir; normalize satır sayısı **86.251 olmak zorunda değil**, çünkü aynı sayaç/dönem kaynak satırları birleştirilir.
7. `partial` kalırsa ya da normalize satır 0 ise ikinci çekimi başlatmayın. `diagnose_lum_health.py` raporunu tekrar alın; dosya, kilit veya `.trash` içeriğini silmeyin.

## Diğer iki darboğaz: henüz değiştirilmedi

- Katalog: 133 manifestin JSON okuması 7,515 sn; 7,673 sn toplam. Bu, ana iş parçacığında yapılırsa kullanıcı donma görür. Daha sonra ekran listesinin arka plana alınması ve güncel/iptal edilebilir cache ile çözülmesi planlanıyor.
- Filtre ve Çöp Kutusu: henüz ölçülmedi. Önce mevcut **tanılama** paketindeki scriptle aşağıdaki read-only ölçümleri yapın. Filtre testi `SELECT DISTINCT` nedeniyle veri tarayabilir; veri çekimi sırasında çalıştırmayın.

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_lum_health.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --only filter --filter-dataset approved_meter --filter-column "Okuma Tipi" --probe-timeout 60 --output-dir .\lum_health_reports\filter

.\.venv\Scripts\python.exe scripts\diagnose_lum_health.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --only trash --trash-run-id BOS_CEKIM_RUN_ID --probe-timeout 90 --output-dir .\lum_health_reports\trash
```

`BOS_CEKIM_RUN_ID` yerine boş olduğunu bildiğiniz çekimin gerçek Run ID'sini yazın. Bu komutlar taşıma/silme yapmaz. `lum_health_report.md` ve `lum_health_report.json` dosyalarını paylaşmadan önce kurum içi hassas bilgileri kontrol edip anonimleştirin.

## Sınırlar ve güvenlik

- Geliştirme konteynerinde DuckDB/PyArrow/PySide6 bulunmadığından Windows/gerçek SMB entegrasyonu **henüz doğrulanmadı**; bu paketteki çevrimdışı testler başarıyla çalıştı, Windows testini kullanıcı çalıştırmalı.
- Onarım yalnızca **mevcut, bitmiş `partial` onaylı sayaç çekimi**, ham dosya ve batch uyumu, mevcut `normalization_errors` kaydı, çözülmemiş EPYS request hatası olmaması ve yeni neslin henüz yayımlanmamış olması koşullarında çalışır.
- İşlem tekrar eden ham EPYS istekleri yapmaz, ham `approved_meter` Parquet dosyalarını üzerine yazmaz veya silmez. Tarihsel hata Parquet kayıtları korunur.
- Uygulamanın genel performans problemi bu hotfix ile bitmiş sayılmaz. Katalog, filtre ve Çöp Kutusu için ayrı Windows ölçümleri gerekir.
