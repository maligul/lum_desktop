# Paket B1 — Güvenli Durdurma ve Kaldığı Yerden Devam (v0.1.29)

## Kapsam ve güvenlik sınırları

Bu sürüm **Çöp Kutusu / kalıcı silme içermez**; B2 ayrı pakettir. LÜM Özet,
Onaylı Sayaç, saatlik üretim/tüketim/usulsüzlük, Onaylı Sayaç Saatlik ve
Tek/Üç Zamanlı Sayaç Detay çekimlerinde çalışan işlere durdurma isteği iletir.
Durdurma işlem sonlandırma değildir. Başlamış HTTP istekleri ve writer
kuyruğundaki Parquet yazmaları sonuçlanır; **uygulamayı zorla kapatmayın**.
Servis veya paylaşımlı disk yanıtı sürerse, durdurma da bekleyebilir.

Durdurma tamamlandığında manifest durumu `stopped_partial` veya `stopped_empty`
olarak kaydedilir. `stopped_partial` yalnızca uygun çekim ekranında, **kısmi**
olarak seçilebilir; aşağı akışın otomatik `latest` kaynağı olarak seçilmez.
`run_id`, ilk `started_at`, dönem ve başlangıç parametreleri korunur.
Yeni ham Onaylı Sayaç kayıtları gelirse eski `approved_meter_normalized`
görünümü **geçersizleştirilir**; tüm parçalardan tek ve güncel jenerasyon
hazırlanmadan tekrar yayımlanmaz.

### Ekran kullanımı

1. **Veri Yönetimi** bölümünde dönem, işlem ve yenileme biçimini seçin.
2. Yeni bir çekim için `Çekime devam et = Yeni çekim oluştur (varsayılan)`
   bırakın. Başlat'a basın.
3. Çekim sırasında **Güvenli Durdur**'a bir kez basın. Uygulama `Durduruldu`
   durumunu bildirene kadar açık kalsın. Pencereyi kapatma girişimi aktif
   çekim varken engellenir ve durdurma ister.
4. Daha sonra aynı dönem ve işlem için **Devam edilebilir çekimleri listele**
   butonuna basın. Önceki çekimi Run ID etiketiyle açıkça seçin.
5. Onaylı Sayaç devamında `Eksik/hatalı ID'leri tamamla` seçili olmalıdır.
   Saatlik devamında önceki çekimin **aynı yenileme modu** kullanılmalıdır.
6. **Veri Yenilemeyi Başlat** ile aynı Run ID üzerinde kaldığı yerden devam
   edin. Tamamlanmış/sağlam kaynak batch'leri yeniden yazılmamalıdır.

Önceki sürümlerdeki `running`/`partial` çekimler yeni sürümdeki kaynak
Run ID sabitleme alanlarını taşımıyor olabilir; bu durumlarda güvenli
otomatik devam engellenir. **Eski çekimi elle düzenlemeyin.** Yeni çekim
başlatın. `Tam yenileme` yeni Run oluşturur.

## v0.1.29.post1 notu

v0.1.29 sürümünün Windows testlerinde görülen `auth.cas_url` ve
`write_parquet_atomic(..., metadata=...)` hataları, testlerin sahte
kurulum verilerinden kaynaklanıyordu. Üretim konfigürasyonuna veya
`config.toml` dosyasına sahte bir URL yazmayın. v0.1.29.post1 test
fikstürlerini düzeltir. Testler yine başarısız olursa **tam traceback**
ile birlikte paylaşın; yeni hatalar çalışma mantığının ayrıca
incelenmesini gerektirebilir.

## v0.1.29.post2 notu

Saatlik veri kaynaginin `SELECT DISTINCT` sorgusunun sirasi SQL tarafindan
garanti edilmez (`ORDER BY` bulunmuyor). Testte sabit `[3,4]` ve `[3]`
devam listesi beklenmesi yanlis pozitif hataya neden oluyordu. Yeni testler
ilk iki basarili ID ile devam edilen ID'lerin birlesiminin tam kaynak
kumesi olmasini, her ID'nin yalniz bir kez sorgulanmasini ve orijinal
kaynak Run ID'nin korunmasini kontrol eder.

Yalnizca test paketi uygulanirsa mevcut veri, `config.toml` ve program
koduna dokunulmaz; yeniden veri cekimi gerekmez.

## Windows testleri (gerçek .venv)

Proje klasöründe PowerShell:

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_file_lock.py tests\test_cancellation_and_http.py tests\test_bounded_cancellation.py tests\test_run_stop_resume.py tests\test_resume_checkpoint_integrity.py tests\test_monthly_stop_resume.py tests\test_meter_requests_cancellation.py tests\test_meter_normalization_resume.py tests\test_hourly_stop_resume.py tests\test_hourly_writer_stop.py tests\test_data_management_stop_qt.py tests\test_resume_selection_pure.py -q
Remove-Item Env:QT_QPA_PLATFORM
```

Sonra `python -m pytest -q` ile **tam proje testini** çalıştırın; hata/skip
olursa ilgili çıktıyı ayırın. Bu geliştirmenin konteynerinde PySide6,
DuckDB ve PyArrow olmadığından entegrasyon testleri doğrulanamadı.

## Windows/SMB kabul senaryoları — üretim öncesinde zorunlu

**Kritik:** `common_root` için gerçek üretim ağ yolunu DEĞİL, yeni ve boş
bir TEST klasörünü (`LUM_B1_TEST`) kullanın. Gerçek EPYS yerine güvenli
sahte servis yanıtlarıyla veya kontrollü küçük test listesiyle çalışın.

1. Test klasörünü ve eski `config.toml` dosyasını yedekleyin. Tüm bilgisayarlarda
   v0.1.28 ve öncesi LÜM yazarlarını kapatın. **Eski ve yeni istemciler aynı
   paylaşımı aynı anda yazmamalıdır.**
2. 20 test ID'lik çekimde birkaç başarılı kaydı kontrol edip **Durdur** deyin.
   İş bitince `stopped_partial`, `stop_requested_at` ve `stopped_at` alanlarını
   inceleyin. Durdurma tamamlanmadan pencerenin kapanmadığını doğrulayın.
3. Aynı dönem/işlemde eski Run ID'yi **manuel seçerek** devam edin. Run ID
   değişmemeli. Sonuçları baştan yapılan bağımsız test çekimiyle sayaç ID +
   dönem + satır sayısı bakımından karşılaştırın; çoğalma olmamalı.
4. Saatlik çekimde durdurmayı yazıcı kuyruğu doluyken deneyin. İş bitince
   yazılan Parquet dosyalarının ve `_batches/*.json` dosyalarının tutarlı
   olduğundan emin olun. Resume'da aynı kaynak Run ID korunmalı.
5. Onaylı Sayaç normalizasyonunda eski jenerasyon üzerine ekleme yapılmadığını;
   yeni jenerasyonun tek set olarak göründüğünü kontrol edin. İki tarih
   parçası + tam dönem örneğinde tutar iki kez toplanmamalı.
6. **İki farklı Windows bilgisayarı** üzerinden aynı test dönemi/grubu için
   aynı anda çekim başlatmayı deneyin. Yalnız biri yazma kilidi almalı.
   Diğerinin kilit hatası vermesi gerekir. Bir sürecin kilidi 13 saat
   geçmiş olsa bile *çalışıyorsa* başka süreç kilidi devralmamalı.
7. Test ortamında işlem ortasında uygulamayı kapatıp açın (üretimde bunu
   denemeyin). Eksik dosya içeren batch'in kaynak ID'si tamamlanmış
   sayılmamalı; bozuk/uzak sahibi belirsiz `.lock` otomatik devralınmamalı.

## Geri dönüş

Testte sorun görülürse yeni çekim başlatmayın, çalışan çekimin güvenli
şekilde durdurulmasını bekleyin ve **tam yedekten** eski uygulamaya dönün.
Yeni `*.guard` veya `.lock` dosyalarını elle silmeyin. Farklı sürümün
aynı run'ı yeniden başlatmasını denemeyin. Daha önce alınan bağımsız
Parquet ve manifest kopyaları korunmalıdır.

B2 Çöp Kutusu geliştirmesi yalnız bu Windows/SMB kontrolleri geçtikten
sonra ortak veri dizininde etkinleştirilmelidir. Bu kaynak paketinin
hazırlanması canlı EPYS testi veya SMB eşzamanlılık kabulü anlamına gelmez.
