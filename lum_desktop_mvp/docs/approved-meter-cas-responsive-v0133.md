# v0.1.33 — Onaylı Sayaç Çekimi: CAS/TGT ve Donma Teşhisi

**Durum:** Windows + gerçek EPYS ve SMB doğrulaması gerektiren test sürümü. Bu paketin testleri EPYS'ye canlı istek yapmaz.

## Ne değişti?

1. **CAS/TGT isteği:** `POST <cas_url>/v1/tickets`, `application/x-www-form-urlencoded`, `Accept: text/plain`, `data={username,password}`, `timeout=60` (yapılandırılabilir `auth.tgt_timeout_seconds`). `raise_for_status` korunur. `response.text.strip()` sonucu `TGT-` ile başlamıyor veya yalnızca `TGT-` ise hata verilir. Hatalı yanıt belleğe alınmaz. SSL doğrulama ayarları korunur.
2. **QA/PROD kontrolü:** Resmî `cas-qa.epias.com.tr` adresi ile `epys.epias.com.tr` servisi ya da tersine PROD CAS ile `epys-qa.epias.com.tr` karıştırılırsa başlamadan yapılandırma hatası verilir. Özel kurum ağ geçitleri bu basit alan adı kontrolünden otomatik olarak reddedilmez.
3. **İlk TGT kontrolü:** Onaylı sayaç için CAS/TGT testi, ağdaki büyük özet dosyalarının taranmasından **önce** yapılır. Ayrıca Veri Yönetimi'nde **CAS / TGT Bağlantısını Sına** butonu vardır: arka planda çalışır, TGT veya parolayı göstermez ve **sadece CAS erişimini** sınar. Başarılı CAS testi, EPYS servis yetkilerinin de doğrulandığı anlamına gelmez.
4. **Boş parola alanı:** `EPYS_PASSWORD` ortam değişkeni tanımlıysa kullanılır; parolayı arayüzde göstermeye gerek yoktur. Ekranda açıkça yazılmış bilgi ortam değişkeninden önceliklidir.
5. **Bekleme görünürlüğü:** Kilit, üretim/tüketim EIC taraması, sayaç ID gruplaması, API, normalizasyon ve toplam süre görünür. 15 saniye yanıtsız paralel isteklerde EPYS yanıtı bekleniyor mesajı gelir. Bu, ağ isteğini iptal etmez veya kısa sürmesini garanti etmez.
6. **Bellek sınırı:** Önceki `.df()` ile bütün onaylı sayaç ham verisini tek seferde pandas'a alma kaldırıldı. DuckDB `COPY ... PARTITION_BY` ile **yerel geçici Parquet** bölümlemesi yapılır, ardından bölümler tek tek işlenir. Kaynak Parquet ve Run ID değişmez; tamamlanmamış normalize nesil yayımlanmaz. Yerel diskte ham veri boyutuna yakın ek boş alan gerektirir. Normal kapanışta geçici dosyalar temizlenir; bilgisayar kapanması/sert sonlandırma sonrası artıkları ancak tüm çekimler durduğunda silin.
7. **İş durumu:** `partial` ve `failed` artık yanlışlıkla `Tamamlandı` diye gösterilmez.
8. **Devam et kontrolü:** Seçilen Run ID manifestinin ağ klasöründen okunması da Qt ekranı yerine arka plan işçisinde yapılır. Uyumsuz Run ID hiçbir ETL isteği başlamadan reddedilir.

## config.toml örneği (adresleri mevcut ortamına göre doldur)

```toml
[auth]
cas_url = 'https://cas-qa.epias.com.tr/cas'
ticket_path = '/v1/tickets'
tgt_timeout_seconds = 60
username_env = 'EPYS_USERNAME'
password_env = 'EPYS_PASSWORD'
token_valid_minutes = 45
token_refresh_minutes = 40

# [services] approved_meter_url aynı QA ortamındaki GERÇEK EPYS
# onaylı sayaç endpoint'i olmalıdır; URL yolunu değiştirmeyin.

[http]
verify_ssl = true
connect_timeout_seconds = 15
read_timeout_seconds = 180
max_attempts = 5
```

**Önemli:** Üretim ortamında CAS URL'si QA olmamalı. `https://cas-qa.epias.com.tr/cas` bir **QA** örneğidir. `cas_url` içine `/v1/tickets` kısmını bir daha eklemeyin; `ticket_path` bunu ekler. Parolanızı kodda, config'te veya hata çıktısında paylaşmayın. `verify_ssl=false` kullanarak sertifika kontrolünü devre dışı bırakmayın; kurumsal CA sertifikasını yapılandırın.

## Windows otomatik testleri

Mevcut `.venv` ve kendi `config.toml` dosyanızı koruyun. Programın kök klasöründen çalıştırın:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest tests\test_tgt_contract.py tests\test_cas_environment_match.py tests\test_desktop_auth_credentials.py tests\test_meter_heartbeat.py tests\test_meter_local_staging.py tests\test_approved_meter_auth_preflight.py tests\test_approved_meter_staging_integration.py tests\test_approved_meter_auth_qt.py tests\test_meter_processing.py tests\test_meter_request_recovery.py tests\test_meter_requests_cancellation.py -q -rs
Remove-Item Env:QT_QPA_PLATFORM
```

Burada `test_approved_meter_staging_integration` gerçek **yerel** DuckDB COPY ve PyArrow okumasını test eder; QA/PROD EPYS ağına bağlanmaz.

## Manuel kabul — mutlaka ayrı TEST veri kökünde

1. v0.1.33'ü **ayrı klasöre** açıp eski `.venv` ve `config.toml` ayarlarınızı kontrollü biçimde kullanın. Var olan canlı Run ID veya normalizasyon dosyalarını silmeyin.
2. `paths.common_root_dir` için ayrı test klasörü kullanın. Onaylı sayaca kaynak olabilecek aynı dönemden tamamlanmış `monthly_summary` verisi bulunmalı; aksi hâlde "özet kaynak yok" hatası beklenir.
3. **CAS / TGT Bağlantısını Sına** ile kimlik doğrulamayı sınayın. Yanıt: *başarılı* veya açık CAS hatası. TGT metni/loglarda bulunmamalı.
4. **Onaylı sayaç** çekimi başlatıp aşamaları kontrol edin: CAS/TGT → kilit → üretim/tüketim Parquet taraması → istek planı → EPYS sayfalama → yerel normalizasyon. İşlem süresi etiketi güncellenmeli ve diğer UI kontrolleri yanıt verebilmeli.
5. Önce küçük dönemde/az kaynakta test edin. Veri çekiminin sonunda manifest durumu, ham sayaç sayısı, normalize sayaç sayısı ve hata kayıtlarını kontrol edin. Eksik kayıtlar `partial` olmalı; `success` sayılmamalı.
6. İstekler yanıt vermiyorsa logdan aşamayı, çalışan worker sayısını, son ilerleme süresini, CAS ve EPYS hostlarını kontrol edin. Paylaşıma açılacak logdan kullanıcı/parola/token, kişisel ID veya hassas verileri çıkarın.
7. Donma devam ederse `http.max_attempts=2`, `http.read_timeout_seconds=60`, `etl.approved_meter_max_workers=4`, `etl.approved_meter_pending_factor=3` **yalnız test profili için** deneyin. Bunlar veri çekiminin tamamlanma oranını etkileyebilir; üretim ayarlarını otomatik değiştirmeyin.
8. Normalizasyon sırasında diskte geçici veri oluşur. Kullanılabilir yerel disk alanını kontrol edin. `LOCALAPPDATA\LUMDesktop\cache\approved_meter_staging` içindeki dosyalara çalışan çekim varken dokunmayın.

## Hata nerede bekliyor, nasıl anlayacağız?

- **CAS/TGT aşaması:** Hatalı kimlik, QA/PROD karışıklığı, CA sertifikası, DNS veya proxy.
- **Kilit:** Aynı dönem için başka bilgisayarda çekim devam ediyor olabilir.
- **Özet taraması:** Büyük paylaşımlı Parquet dosyaları veya SMB gecikmesi.
- **EPYS yanıtı bekleniyor:** HTTP timeout / retry, yanıt kodu, servis kapasitesi; `read_timeout_seconds=180` ve `max_attempts=5` birlikte uzun bekleme oluşturabilir.
- **Yerel diskte parçalara ayrılıyor:** Ham verinin yerel geçici Parquet aşamasına aktarılması; diskte boş alan ve ağ hızı önemli.
- **Kısmi tamamlandı:** `errors` ve `normalization_errors` sonuçlarını inceleyin; önceki başarılı kayıtlar korunmuştur.

**Sınır:** İnternet erişimi olmayan geliştirme konteynerinde canlı QA/PROD servisi ve gerçek Windows DuckDB/PyArrow/Qt entegrasyonu test edilemedi. İlk kullanım izole test kökünde olmalı.
