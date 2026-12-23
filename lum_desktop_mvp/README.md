### v0.1.53 — Güneş baz profili (K10), ayarlanabilir eşikler, sapma filtresi

Kılavuz: `GUNCELLEME_v0.1.53.md`.

### v0.1.52 — Güç sınırı (K9), usulsüzlük verisi yerelde, ağırlıklarla yeniden skorlama

Kılavuz: `GUNCELLEME_v0.1.52.md`. Ağırlıkların kullanımı §6'da.

### v0.1.51 — Risk Analizi Faz 2: usulsüzlük benzerliği (K5), Isolation Forest (K6), Excel 6 sayfa

Kılavuz: `GUNCELLEME_v0.1.51.md`. "Bölge" artık sayaç okuyan kurum (dağıtım bölgesi); akran grubunda şehir kullanılır.

### v0.1.50 — Yerel önbellek; risk analizinde onaylı sayaç kaynağı ve arazi/çatı kapsamı

Kılavuz: `GUNCELLEME_v0.1.50.md`.

### v0.1.49 — Risk Analizi Faz 1

"8 Risk Analizi" ekranı: sayaç-ay değişken tablosu, 6 açıklanabilir kontrol, 0–100 risk skoru, Excel. Kılavuz: `GUNCELLEME_v0.1.49.md`. Tanı: `scripts/diagnose_risk.py --run`. Tasarım: `docs/superpowers/specs/2026-12-21-lum-risk-analysis-design.md`.

### v0.1.48 — Kayıtlı raporlar, grafik, sayaç kartı (BI tasarımı Faz 3)

Kılavuz: `GUNCELLEME_v0.1.48.md`. Tanı: `scripts/diagnose_analysis.py --run`.

### v0.1.47 — Yeni Analiz ekranı (BI tasarımı Faz 2)

Alan listesi, raflar (Satırlar / Sütunlar / Değerler / Filtre), ortak alanlar üzerinden tablolar arası otomatik birleştirme, hesaplanan alan, pivot, dışa aktarma. Kılavuz: `GUNCELLEME_v0.1.47.md`. Tanı: `scripts/diagnose_analysis.py`.

### v0.1.46 — Veri Modeli ekranı (BI tasarımı Faz 1)

Kılavuz ve kullanım rehberi: `GUNCELLEME_v0.1.46.md`. Tanı: `scripts/diagnose_data_model.py`.

### v0.1.45 — Ekran 4 hızı: uyarlamalı paralellik, takılma kesici, "veri yok" durumu

Kılavuz: `GUNCELLEME_v0.1.45.md`. Tanı: `scripts/diagnose_fetch_stall.py` (v3), `scripts/epys_latency_probe.py`.

### v0.1.44 — Düzeltme sürümü: Ekran 1 gösterimi, arka plan yazma, EPYS bekleme sınırları

Kılavuz: `GUNCELLEME_v0.1.44.md`. Tanı raporu: `scripts/diagnose_fetch_stall.py` (v2).

### v0.1.43 — Analizde tablo birleştirme, eşleşme denetimi, ortak klasöre yayın

Kılavuz: `GUNCELLEME_v0.1.43.md`.

### v0.1.42 — 7 Analiz ve Raporlama (D2a)

Formüller, formül filtresi, özet/pivot, Excel/CSV/Parquet. Kılavuz: `GUNCELLEME_v0.1.42.md`.

### v0.1.41 — Sütunları Düzenle (D1)

Yol haritası: D1 → D2 (Rapor Hazırla) → D3 → P4 en son. Ayrıntı: `GUNCELLEME_v0.1.41.md`.

### v0.1.40 — P4 kılavuzu (EXE + canlı klasör)

Adım adım kılavuz: `docs/p4-iki-bilgisayar-kabul.md`.

### v0.1.39 — P4 iki bilgisayarlı kabul aracı

Protokol: `docs/p4-iki-bilgisayar-kabul.md`. Kabul tamamlanana dek canlı kökte
Çöp Kutusu işlemi yapmayın.

### v0.1.38 — Takılı çekimler tek adımda kapatılır

Kurulum ve doğrulama: `GUNCELLEME_v0.1.38.md`.

### v0.1.37 — Çöp Kutusu denetimi dakikalardan saniyelere; takılı çekimler kapatılabilir

Kurulum ve Windows doğrulaması: `GUNCELLEME_v0.1.37.md`.

### v0.1.36 — Filtre değer araması donmaz ve iptal edilebilir

"Değerleri Listele" işçide çalışır, İptal düğmesi vardır, eski arama sonucu
yenisinin üzerine yazmaz. Kurulum/doğrulama: `GUNCELLEME_v0.1.36.md`.

### v0.1.35 — Ekran geçişlerinde donma giderildi

Çekim listeleri artık bellekten gelir ve arka planda artımlı olarak yenilenir;
ekran geçişinde ortak klasöre erişilmez. Kurulum ve Windows doğrulaması:
`GUNCELLEME_v0.1.35.md`. Ayrıntı: `CHANGELOG.md`.

### v0.1.33.post1 — Onaylı sayaç normalizasyonu Windows WinError 206 kurtarma (P1)

Ekim 2026 çekiminde görülen `[WinError 206] Dosya adı veya uzantısı çok uzun` hatası için **yeni normalize Parquet neslinin fiziksel klasör adı kısaltıldı**. Kaynak ham Parquet, Run ID, mantıksal `approved_meter_normalized` veri seti ve TGT/EPYS servis çağrıları korunur.

`scripts/retry_approved_meter_normalization.py` mevcut **partial** çekimin yalnızca normalizasyon aşamasını, **EPYS/CAS isteği göndermeden** yeniden çalıştırabilir. Varsayılan önizleme modudur; yazma yalnızca `--execute` ile yapılır ve ortak klasör kilidi korunur. Başarılı onarımda eski `normalization_errors` outcome kaydı yeni bir `success` outcome ile çözülür; geçmiş Parquet hata kaydı silinmez.

İlk adımlar ve Windows kabul komutları: `docs/approved-meter-win206-recovery-v0133post1.md`. **Önce ayrı test veri kökünde doğrulayın; canlı veri üzerinde otomatik uygulamayın.**

# LÜM Desktop MVP

### v0.1.33 — Onaylı sayaç kimlik doğrulama ve ilerleme iyileştirmeleri

Yeni CAS/TGT sözleşmesi (`POST` form ve 60 sn timeout, `TGT-` doğrulaması), QA/PROD servis uyumluluğu, arka planda CAS testi, eksiksiz ilerleme/uyarı göstergeleri ve yerel bölümlü normalizasyon eklendi. Ham Parquet dosyaları ve Run ID değişmez. İlk Windows doğrulaması için `docs/approved-meter-cas-responsive-v0133.md` belgesini okuyun.

Sürüm: **0.1.33 (Onaylı Sayaç CAS/TGT ve Performans Düzeltmesi, TEST sürümü)**


### Package C - Shared column dictionary (v0.1.32)

The sidebar includes `Sutun Sozlugu`. It lets authorized users of the common
LUM_DB folder share descriptive field names without touching stored data.
Choose a group and dataset, click `Sutunlari Bul` (asynchronous metadata
search) or enter the exact physical field name, then define its display name,
semantic type, unit, suggested aggregation and optional canonical field.
Save requires the current dictionary revision; when someone else changes the
shared file first, refresh and reapply your edit. Every edit, removal and undo
is recorded with actor, timestamp and before/after values.

Display captions are shown in table headings, filter pickers and streamed
Excel headers. Filtering, sorting, SQL joins, raw CSV/Parquet fields, EIC,
period request formats and saved runs still use their original identities.
A common caption or canonical field must never silently create a join.

**First-use validation:** Try this version with a separate common root, then
run the Windows Qt and shared-folder tests in
`docs/package-c-column-dictionary-windows.md` before using it in a team.

## 0.1.31 - Paket B2: Arka planda silme kontrolleri ve yeni Veri Yonetimi

- Veri Yonetimi artik uc ayri acilir/kapanir bolum icerir: yeni veri cekme,
  silme islemleri ve islem gunlugu. Silme icin donem/grup ayrica secilebilir.
- Silinecek cekimleri listele, Silme Onizlemesi ve Cop Kutusuna Tasi
  islemlerinin dosya/manifest taramalari Qt ana is parcacigindan ayrildi.
  Tarama surerken ekran calisir; asama, dosya sayisi ve gecen sure gorunur.
- Tarama icin tek gecisli os.scandir kullanilir. Cop Kutusuna tasimada
  veri sahipligi ve bagimliliklar kilit altinda yeniden dogrulanir.
- Cop Kutusu liste yenilemesi de arka plandadir. Tasi/geri yukle sonrasinda
  daha once acilmis tum veri ekranlarini aninda yenilemek yerine bu ekranlar
  bir sonraki ziyaretlerinde yenilenir.
- ETL, EPYS, Parquet icerigi ve kalici silme onay kurallari degismedi.
- Yalniz ayri TEST kokunde kullanin; Windows/SMB kabulunu tamamlayin:
  [`docs/package-b2-ui-async-windows.md`](docs/package-b2-ui-async-windows.md).

## 0.1.30 — Paket B2: Geri Alınabilir Çöp Kutusu (test sürümü)

- **Veri Yönetimi** bölümünde dönem/çekim seçimi, manifest + dosya
  sahipliği önizlemesi ve onaylı **Çöp Kutusuna Taşı** işlemi.
- Sol menüde **Çöp Kutusu**: silinen çekimleri görüntüleme, **Geri Yükle**,
  işlem günlüğü kurtarma ve **teknik Run ID + ikinci onay** ile kalıcı silme.
- Manifest/Parquet baytları Çöp Kutusunda değiştirilmeden korunur;
  `running` çekimler, başka run'ın referans verdiği dosyalar ve aktif
  okuma/Excel işlemleri engellenir. Ağ kesintilerinde işlem günlüğü ve
  geçici mezar taşı kayıtları tutulur.
- `RunCatalog` paylaşılan önbellek epoch'una ve taşınma işaretlerine bakar;
  sorgu/Excel/E0 ve saatlik kaynak okuyucuları okuma süresi boyunca
  ortak read-lease kaydı tutar.
- **ÜRETİMDE KULLANMAYIN:** B1 canlı Durdur/Devam kabulü ve B2'nin iki
  bilgisayarlı Windows/SMB testi henüz yapılmadı. Yalnız ayrı yedekli
  test kökünde doğrulama: [`docs/package-b2-trash-windows.md`](docs/package-b2-trash-windows.md).

## 0.1.29 — Paket B1: Güvenli Durdurma ve Kaldığı Yerden Devam

- Veri Yönetimi ekranındaki **Güvenli Durdur** butonu yeni HTTP isteklerini ve yeni görevleri durdurur; başarılı kayıtların Parquet yazımlarının bitmesini bekler.
- `stopped_partial` / `stopped_empty` durumları ve zaman damgaları manifestte korunur; aktif işlem bitmeden pencere kapanmaz.
- **Devam edilebilir çekimleri listele** butonundan yalnızca grup, dönem, veri türü, yenileme modu ve kaynak Run ID eşleşen çekimler **manuel** seçilerek aynı Run ID ile devam ettirilir.
- 10'lu onaylı sayaç isteklerinde tamamlanan sayaç sonuçları korunur; yeniden başlayan normalizasyon yalnız güncel tüm ham dosyalardan tek jenerasyon yayımlar.
- Dosya kilitleri canlı uzak/yerel çekimlere yaş nedeniyle müdahale etmez; bilinmeyen sahipler otomatik devralınmaz. **v0.1.28 ve eski yazıcılarla eşzamanlı çalıştırmayın.**
- Windows testleri ve zorunlu iki bilgisayarlı SMB kabulü: [`docs/package-b1-stop-resume-windows.md`](docs/package-b1-stop-resume-windows.md). **B2 Çöp Kutusu bu sürümde bulunmaz.**

## 0.1.28 — Tarih filtreleri, değer önerileri ve hızlı başlangıç

- Veri Yönetimi dönem alanının tamamı tıklanabilir; takvim Türkçedir. Liste dönemleri Türkçe ay adıyla görüntülenir, EPYS parametreleri `YYYY-MM` kalır.
- Tarih ve saat filtrelerinde `01.10.2026` ve `01.10.2026 - 13.20` kullanılabilir. Var olan ham ISO filtreleri korunur.
- Filtre alanındaki **Değerleri Ara**, yalnızca seçilen sütuna ilişkin en fazla 100 farklı değeri getirir; arama desteklenir. Sonuçlar Türkçe görüntülenir ve seçildiğinde ham veri değeri kullanılır.
- Ana pencere başlangıçta yalnızca ilk ekranı oluşturur; diğer ekranlar ilk açıldığında yüklenir. GUI manifest katalogları 10 saniyelik paylaşılan bellek önbelleğini kullanır ve yeni çekim bildirildiğinde önbellek temizlenir.
- Parquet verileri, Run ID, EPYS servis payloadları ve normalizasyon hesapları değişmez.
- Windows testleri ve kullanıcı doğrulaması: `docs/package-a2-filter-startup.md`.

## 0.1.27 — Türkçe tarihler, okunabilir Run ID ve takvim

- Çekim listeleri `gg.aa.yyyy - ss.dd` gösterir. Aynı dakika çakışmalarında kısa ek eklenir; **sağ tık → Tam Run ID kopyala** ile teknik kimlik alınır.
- Veri Yönetimi dönemi Türkçe takvimle seçilir; EPYS isteği hâlâ `YYYY-MM` alır.
- Tablo ve Excel tarihli alanları Türkçe gösterir, özgün sorgu değerleri ve sayısal hassasiyet korunur. Excel'de tarih/saat hücreleri gerçek tarih türünde tutulur.
- Parquet/manifest/ETL/EPYS davranışında değişiklik yoktur. Ayrıntılar: [`docs/package-a-turkish-ui.md`](docs/package-a-turkish-ui.md).

## 0.1.26 — Üretim karşılaştırmasında EIC ve `isLastVersion` boş sonuç kurtarma

**3. ekran / Üretim Karşılaştırması:** `summary__meterId` boşsa EIC
(`uniqueId`, `eic`, `etsoCode`, `uniqueId/eic`, yapılandırılmış sütun) üzerinden
hesaplanıp görünür. Örnek: `40Z000001823999E` → `1823999`.
Dolu kaynak sayaç ID'leri kesinlikle değiştirilmez. EIC türetimi yalnız
SQL sanal görünümündedir: eski LÜM Özet çekimlerinde yeniden çekim gerekmez,
Parquet/manifest dosyaları değişmez. E0 teşhis aracı aynı kuralla çalışır.

**2. ekran / Onaylı Sayaç çekimi:** Normal 10'lu sorguda eksik sayaç varsa
tekli `isLastVersion: true` sorgusu denenir. Bu da boşsa, aynı meterId ve
dönem için `isLastVersion: null` sorgusu gönderilir. Servisin döndürdüğü
satırlardan en güncel `version` seçilir; eşit son sürüme ait parçalar
birlikte tutulur. İstekler ayrı kaydedilir; yanlış/boş sürümde kayıt
uydurulmaz ve hata görünür. Veri çekiminin güncellenmesi için **yeni bir
Onaylı Sayaç / Tam yenileme run'ı** başlatılması gerekir.

Önce kendi Windows `.venv` ortamınızda şu testleri çalıştırın:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_summary_meter_eic_fallback.py tests\test_meter_last_version_fallback.py tests\test_meter_last_version_payload.py tests\test_meter_version_fallback_integration.py tests\test_meter_request_recovery.py -q
```

Canlı EPYS ortamında `isLastVersion: null` yanıt biçimi burada
teyit edilmedi; testte sahte servis kullanıldı. Ayrıntılı çalışma ve
kontrol noktaları: [`docs/meter-eic-version-recovery.md`](docs/meter-eic-version-recovery.md).

## 0.1.25 — 2. ekran varsayılan normalize görünüm ve rapor yolu

**2. Onaylı Sayaç Verileri** ekranında **Görünüm** alanı artık normalize
edilmiş `approved_meter_normalized` veri setini (mevcutsa) varsayılan seçer.
Sorgula ve **Filtrelenen Veriyi Excel'e Aktar** aynı seçili veri setini kullanır.
Ham EPYS kayıtları silinmez: ``Ham servis kayıtları`` görünümü ayrıca
seçilebilir. Normalize veri seti yoksa ham kayıtlar açıkça belirtilerek
gösterilir. ``Tüm çekimler`` seçilirse aynı sayaç farklı çekimlerde
tekrarlanabileceğinden mükerrer toplama uyarısı görüntülenir.

**Not:** Bu bir gösterim ve dışa aktarma düzeltmesidir; geçmiş çekimlerin
Parquet dosyaları yeniden hesaplanmaz. Eski normalizasyon algoritmasıyla
üretilmiş dönemler için güvenilir yeni normalizasyon isteniyorsa **Tam yenileme**
gerekir. Ayrıntılar: [`docs/approved-meter-screen2.md`](docs/approved-meter-screen2.md).

E0 teşhis komutu artık ürettiği `summary.json`, `examples.csv` ve
`unmatched_details.parquet` dosyalarının **tam konumlarını** terminale
ayrı ayrı yazar. Varsayılan klasör Windows'ta `%LOCALAPPDATA%\LUMDesktop\cache\merge_diagnostics`.
Dosyaları proje yanında görmek için isteğe bağlı `--output-dir ".\LUM_Raporlar"`
parametresini kullanın. Üçüncü ekranın birleştirme kuralı değişmedi.

## 0.1.24 — 10'lu sayaç sorgusu kurtarma ve dönemlik normalizasyon

Onaylı sayaç çekiminde 10'lu `meterIds` sorgusu hata verirse, bu gruptaki
sayaçlar **aynı EPYS servisine** birer adet `meterIds: [id]` ile sorgulanır.
Grup yanıtı başarılı olup bazı sayaç ID'leri eksikse yalnız eksikler tek tek
yeniden sorgulanır. Başarılı sonuçlar kaybolmaz; kalıcı başarısız tekil ID'ler
`errors` veri setinde ve tamamlanma kayıtlarında ayrıca gösterilir.

Normalizasyon artık `meterId + effectiveDate dönemi` bazında yapılır.
`version` farklı olsa da **1-8 + 9-30 + 1-30** kırılımında tam ay aralığı
(1-30) bir kez esas alınır. Tam aralık yoksa çakışmayan kısımlar toplanır;
çakışan/kesin hesaplanamayan kısımlarda miktar boş bırakılır ve
`cakisan_araliklar_toplanmadi` durumu yazılır. Böylece eksik/verisi
şüpheli dönemde hatalı toplam üretilmez.

**Önemli:** Geçmiş çekimlerin Parquet dosyaları kendiliğinden değiştirilmez.
Bu düzeltmeleri veri yönetiminde **Tam yenileme** ile başlatılan **yeni bir
onaylı sayaç run'ında** doğrulayın. Eski run'ların otomatik onarımı ve
kesintiden sonra eski normalize partition'larının yenilenmesi bu paket
dahilinde değildir. Ayrıntılar:
[`docs/meter-recovery-normalization.md`](docs/meter-recovery-normalization.md).

## 0.1.23 (E0) — Özet + onaylı sayaç çevrimdışı eşleştirme teşhisi

`python scripts/diagnose_merge.py` komutu, üçüncü ekrandaki mevcut `LEFT JOIN`
koşulunun eşleşmeyen kayıtlarını **canlı EPYS çağrısı olmadan** inceler. Kendi
`run_id` çiftinizi ve dönemi seçerek toplam/kayıp/çoğalan satırları, aday
normalizasyon açıklamalarını, yerel Parquet ayrıntısını ve maskeli CSV örnekleri
üretebilirsiniz. **Mevcut ekran, veri dosyaları, `config.toml` ve API istekleri
değişmedi.** Tam Windows komutu ve paylaşım uyarıları için
[`docs/merge-diagnostics.md`](docs/merge-diagnostics.md) belgesine bakın.

## 0.1.21 — Üretim ve tüketim saatlik istek hızını ölçme

`scripts/diagnose_hourly_speed.py`, mevcut LÜM özetindeki üretim ve tüketim
detay ID'lerinden her grup için küçük bir örnek seçer. İlk komut yalnız
kaynakları sayar; canlı API isteği yapmaz:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_hourly_speed.py --config config.toml --period 2026-08
```

Yerelde canlı ölçümü başlatmak için `--execute` ekleyin. Varsayılan ölçüm
grup başına 12 ID, toplam en çok 24 kaynak ID, 4 worker, ID başına en
çok 3 sayfa ve her sayfa için 1 deneme kullanır (normal durumda en çok
72 sayfa isteği):

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_hourly_speed.py --config config.toml --period 2026-08 --execute --output hourly_speed_diagnosis.json
```

### A1: saatlik tüketim worker kıyaslaması

Mevcut `diagnose_hourly_speed.py` artık `--dataset consumption` ve
`--worker-levels 4,8,12` seçeneklerini destekler. `--execute` olmadan
CAS/EPYS'ye istek atılmaz. Tam Windows komutları, rapor alanları,
veri güvenliği ve olası hata durumları için
[`docs/hourly-consumption-benchmark.md`](docs/hourly-consumption-benchmark.md)
belgesine bakın.

Çıktı, başarılı isteklerin medyan ve %90 sürelerini, ortalama satır/sayfa
sayısını ve hata türlerini iki servis için ayrı gösterir. JSON raporu seçilirse
ayrıca her örnek ID'nin süresi ve sayfa süreleri bulunur; parola, TGT veya
yanıt verileri bulunmaz. Sonuçlar ETL kataloğuna ya da tamamlanan ID
işaretlerine yazılmaz. Önce bu küçük örnekle ölçün. Yavaşlama yalnız daha
yüksek paralellikte görülüyorsa `--workers 12 --per-dataset 24` ile ayrı bir
ölçüm yapılabilir; bu seçenek daha çok canlı sorgu oluşturur. Normal ETL'nin
retry davranışını taklit etmek için isteğe bağlı `--max-attempts 5` kullanılabilir;
bu durumda timeout'lu ID'ler uzun süre bekleyebilir. Kısa bir ön test için
`--read-timeout 30` verilebilir; bu ayar yalnız tanı scriptinin o çalışmasında
geçerlidir. Canlı servise bu paket
hazırlanırken istek yapılmadı.

## 0.1.20 — Ayrı saatlik ekranlar ve kontrollü yazma kuyruğu

Veri Yönetimi'nde 4 numaralı çekim için **Saatlik Üretim** ve **Saatlik
Tüketim** ayrı işlemlerdir; ikisini birlikte çeken seçenek kaldırıldı.
Sol menüde ve sonuçlarda da ayrı ekranlar kullanılır. 5. ve 6. ekran
başlıkları sırasıyla **5- Onaylı Sayaç Verileri- Saatlik** ve
**6- Tek/Üç Zamanlı Sayaç Detay** olarak güncellendi.

5. ve 6. çekimlerde bekleyen Parquet yazma işleri varsayılan olarak en çok
bir iş ile sınırlandırılır. Önceden 5'e dayanan kuyruk, ortak diske yazmanın
HTTP isteklerinden daha yavaş ilerlediğini gösteriyordu; sınır, RAM'de
biriken büyük satır listelerini azaltır. HTTP istekleri için bekleyen iş
çarpanı da bu iki çekimde 3'tür (20 worker için en fazla 60 future).
Bu ayarlar yalnız 5/6'ya uygulanır; 4'ün ayarları ayrıdır. Mevcut
`config.toml` dosyasına eklemek isteğe bağlıdır; varsayılanlar geçerlidir:

```toml
[etl]
approved_meter_hourly_write_queue_size = 1
approved_meter_hourly_pending_factor = 3
```

İlerleme logu `yazma kuyruğu: n/1` ve `yazıcı bekleme` sürelerini gösterir.
İş bitince Parquet oluşturma, ortak alana kopyalama ve manifest yazma süreleri
ayrı raporlanır. Her checkpointte önceki bütün hata kayıtlarını yeniden sayma
işi de kaldırıldı. Kuyruk sınırı tek başına yazma hızını artırmaz; yerel
ölçümde baskın kalan aşama sonraki performans ayarını belirler. Çalışan bir
işlem yeni kodu kullanmak için uygulama yeniden açılarak tekrar başlatılmalı;
**Eksik/hatalı ID'leri tamamla** modu başarıyla kaydedilen ID'leri atlar.
Canlı EPYS servisine bu sürüm hazırlanırken istek yapılmadı.

## 0.1.19 — Saatlik period kaynağı effectiveDate

Onaylı sayaç ham satırındaki `effectiveDate` → saatlik POST payload'ındaki
`period`; aynı satırdaki `version` → `version`, `meterId` → `meterId`.
Kaynak satırda `effectiveDate` kayıtlıysa **onaylı sayaç verisini yeniden
çekmeniz gerekmez**. 5. ve 6. ekranlardaki ayrı okuma tipi yönlendirmesi
korunur. Kaydedilmiş alanı API'ye bağlanmadan görmek için:

```powershell
.\.venv\Scripts\python.exe scripts\check_approved_meter_effective_date.py --config config.toml --period 2026-08
```

`effectiveDate` boşsa ilgili sayaç için saatlik sorgu başlatılmaz. 0.1.18'deki
`period` zorunluluğu yanlış sütun adına dayanıyordu ve kaldırıldı.

## 0.1.18 — Onaylı sayaç period kaynağı

Bu bölüm önceki sürümün yanlış `period` varsayımına dayanıyordu.
0.1.19'daki `effectiveDate` kuralı geçerlidir.

## 0.1.17 — Eski onaylı sayaç kaynaklarıyla uyumluluk

Bu bölüm 0.1.17 davranışını açıklar; kayıtlı çekim dönemini `period`
yerine kullanma kuralı 0.1.18'de geri alınmıştır. Güncel kural yukarıdadır.

## 0.1.16 — Tek/üç zamanlı sayaçları ayırma

Onaylı sayaç ham yanıtındaki `readingType.key` `SINGLE_PHASE` veya
`THREE_PHASE` ise 6. ekrandaki çekim için ayrı servis kullanılır. Diğer
tipler 5. ekranda mevcut saatlik servisi kullanır. İki servise de aynı
satırdaki `effectiveDate` değeri payload `period` alanında, `version` ve
`meterId` ise kendi alanlarında POST/JSON ile gönderilir.

Mevcut `config.toml` dosyanızın **[services]** bölümüne yalnız şu satırı
ekleyip kurum servis adresini doldurun (bölüm başlığını tekrar eklemeyin):

```toml
approved_meter_phase_hourly_url = "BURAYA_TEK_UC_ZAMANLI_SAATLIK_SERVIS_URL"
```

Veri Yönetimi ekranında **5 — Onaylı sayaç saatlik (diğer)** ve
**6 — Tek/üç zamanlı sayaç saatlik** çekimlerini ayrı başlatın. Çekim
sonuçları farklı ekranlarda, hata kayıtları farklı işlem gruplarında görünür.
Önceki sürümlerin 5. ekranda tuttuğu karma çekimler ortak alanda silinmez;
yeni ekranlara taşınmaz ve yeni `Eksik/hatalı` kontrolünde tamamlanmış
sayılmaz. Temiz ayrım için her iki grubun ilk çekiminde ilgili ID'ler birer
kez yeniden istenir. Kaynak onaylı sayaçta `readingType.key` veya `Okuma Tipi`
bulunmuyorsa kaynak güvenli biçimde ayrıştırılamayacağından çekim durur.
Uygulama kaynak kodu değişmiştir; EXE kullanılıyorsa yeniden derlenmelidir.

## 0.1.13 — Onaylı sayaç saatlik POST düzeltmesi

Canlı teşhiste GET yönteminin desteklenmediği doğrulandı. Beşinci ekranın
saatlik onaylı sayaç sorguları ve diagnose_meter_hourly.py artık POST + JSON
body kullanır. Önceki sürüm notlarındaki GET açıklamaları tarihsel kalmıştır.
URL, dönem–versiyon–meterId eşleşmesi ve 800 sayfa boyutu değişmedi.
Config değişikliği gerekmez. Scriptin varsayılan json-body seçeneğini kullanın.

Önce şu komutla en fazla üç kaydı deneyin:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_meter_hourly.py --config config.toml --period 2026-08 --limit 3
```

Logda POST görmelisiniz. HTTP 200, servis durumu ve kayıt sayısını kontrol edin.
Başarılıysa uygulamada 5. çekimi Tüm ID'leri yeniden çek ile başlatın; önceki
boş işaretlenmiş kombinasyonlar da böylece yeniden istenir. EXE kullanılıyorsa
Windows'ta scripts/build_windows.py ile yeniden derlenmelidir.
31 yerel test geçti; canlıya istek gönderilmedi.



LÜM özetleri, onaylı sayaç verileri ve saatlik detayları şirket ortak alanında
saklayan; bütün sütunlarda filtreleme, karşılaştırma ve Excel dışa aktarma sunan
PySide6 masaüstü uygulamasının ilk çalışan sürümüdür.

## Bugünkü kapsam

- TGT 45 dakika / güvenli yenileme 40 dakika yönetimi
- Thread başına kalıcı HTTP oturumu, bağlantı havuzu, retry ve backoff
- Dönem bazlı, ezilmeyen veri çekim snapshot'ları
- Parça parça Parquet yazımı ve yarım kalan işlerde checkpoint/resume
- LÜM üretim, tüketim ve usulsüzlük özetlerinin paralel çekimi
- `uniqueId/eic` değerinden mevcut `[4:-1]` kuralıyla `meterId` üretimi
- Sayaç okuyan kurum + 10'lu meter ID paketleriyle onaylı sayaç çekimi
- İç içe JSON objelerinin genel olarak noktalı kolonlara açılması
- `usageType`, `organization`, `meterReadingCompany`, `readingType` yardımcı kolonları
- Full/partial onaylı sayaç normalizasyonu; düşük RAM için meterId hash bölümleri
- DuckDB ile lazy filtreleme, sıralama, sayfalama ve dönem+sayaç ID merge
- Excel sınırında otomatik çoklu sheet ve saatlik export üst sınırı
- GUI'den manuel veri yenileme; kullanıcı adı/parola yalnız bellekte tutulur
- Çekim/normalizasyon hataları için filtrelenebilir ve Excel'e aktarılabilir ekran
- Okuma tipine göre ayrı 5. ve 6. saatlik sayaç ekranları

## Ekranlar

1. **LÜM Özet Verileri:** VKN/grup, üretim, tüketim, usulsüzlük; tek çekim
   veya tüm geçmiş çekimler.
2. **Onaylı Sayaç Verileri:** Ham servis yanıtı veya full/partial normalize
   görünüm.
3. **Özet + Sayaç Karşılaştırması:** Dönem ve `meterId` üzerinden LEFT JOIN;
   özet kolonları `summary__`, sayaç kolonları `meter__` önekini alır.
4. **Saatlik Üretim / Saatlik Tüketim:** Ayrı çekim ve ayrı listeler; ID bazlı
   güncel görünüm, tek çekim veya tüm geçmiş; yalnız filtrelenmiş Excel export.
5. **Onaylı Sayaç Verileri- Saatlik:** Tek/üç zamanlı dışındaki sayaçlar.
6. **Tek/Üç Zamanlı Sayaç Detay:** `SINGLE_PHASE` ve `THREE_PHASE` sayaçlar.

Sol menüde ayrıca **Hata Kayıtları** ekranı bulunur. LÜM özet, onaylı sayaç ve
saatlik detay çalışmalarındaki kısmi hata kayıtları işlem/dönem/çekim seçilerek
incelenebilir, bütün alanlarda filtrelenebilir ve Excel'e aktarılabilir.

Her ekranda kolonlar dosyadan dinamik okunur. Yeni bir servis alanı geldiğinde
kodda sabit kolon listesi güncellemek gerekmez; alan filtre listesine otomatik
girer.

## Ortak kök dizin

`config.toml` içindeki tek parametre bütün ekipte aynı UNC konumunu gösterir:

```toml
[paths]
common_root_dir = '\\sirket_ortak\lum_birimi\LUM'
```

Uygulama aşağıdaki yapıyı kendisi oluşturur:

```text
LUM/
├─ data/
│  ├─ monthly_summary/period=2026-08/run_id=.../
│  │  ├─ tax_groups/
│  │  ├─ production/
│  │  ├─ consumption/
│  │  └─ irregularity/
│  ├─ approved_meter/period=2026-08/run_id=.../
│  │  ├─ approved_meter/
│  │  └─ approved_meter_normalized/
│  └─ hourly_detail/period=2026-08/run_id=.../
│     ├─ production/
│     ├─ consumption/
│     └─ irregularity/
├─ manifests/runs/
├─ locks/
├─ jobs/{pending,running,completed,failed}/
├─ logs/
└─ exports/
```

Ortak alanda paylaşılan tek bir DuckDB dosyası bulunmaz. Parquet dosyaları
ortak ve salt okunur veri katmanıdır; her kullanıcıdaki EXE kendi bellek-içi
DuckDB sorgu motorunu kullanır. Böylece bağımsız bilgisayarların aynı DB
dosyasına eşzamanlı yazma riski oluşmaz.

## Kurulum ve geliştirme çalıştırması

Python 3.14 (64-bit) ile:

```text
py -3.14 -m venv .venv
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Sürüm kontrolünde `Python 3.14.x` görülmelidir. Proje metadata'sı Python
3.12–3.14 aralığını destekler; Python 3.14 kurulumunda pandas 2.3.3+, NumPy
2.4+ ve PyArrow 24+ uyumlu paketleri otomatik seçer.

`config.example.toml` dosyasını `config.toml` olarak kopyalayıp ortak kökü,
CAS adresini ve servis URL'lerini doldurun. Gerçek kullanıcı adı/parolayı bu
dosyaya yazmayın.

```text
.venv\Scripts\python.exe -m lum_app.desktop.app --config config.toml
```

Testler:

```text
.venv\Scripts\python.exe -m pytest -q
```

Beklenen sonuç: `22 passed`.

Otomatik testlerde canlı URL kullanılmaz. HTTP katmanı sahte istemcilerle
çalıştırılır; test suite şirket ağına veya EPYS'e bağlantı kurmaz.

> Windows notu: `pytest` traceback'inde `C:\Python314\Lib\...` görülmesi bu
> sürümde beklenen ve desteklenen durumdur.

## 0.1.9 saatlik detay performansı

Saatlik veri çekiminde ağ istekleri ve ortak klasöre Parquet/checkpoint yazımı
artık üst üste çalışır. Yazma işlemleri tek sırada tutulduğu için manifestler
çakışmaz; sınırlı kuyruk da belleğin kontrolsüz büyümesini engeller.

```toml
[etl]
hourly_max_workers = 15
hourly_pending_factor = 10
hourly_write_queue_size = 2
hourly_checkpoint_every = 250
```

İlerleme alanında `ID/sn` servis hızını, `yazma kuyruğu` ise ortak disk
darboğazını görmeye yardım eder. Kuyruk sürekli `2` ise Parquet/ortak ağ yazımı
isteklerden yavaştır. Kuyruk çoğunlukla `0` iken ID/sn düşükse ana sınır servis
yanıt süresidir. Çalışma tamamlandığında oluşturulan kompakt kaynak-ID indeksi,
sonraki “yalnız eksikleri çek” başlangıcını da hızlandırır.

## 0.1.7 onaylı sayaç normalizasyonu

Servis isteklerinin `%100` olması çekimin tamamlandığı anlamına gelmez; ardından
full/partial normalizasyonu çalışır. Önceki sürümde 32 partition'ın her biri
ortak alandaki bütün ham Parquet dosyalarını yeniden tarıyordu. v0.1.7 ham veriyi
tek seferde okur, aynı DuckDB hash kuralıyla partition'lara ayırır ve ekranda şu
aşamaları ayrı gösterir:

```text
8.424/8.424 request tamamlandı
Sayaç normalizasyonu hazırlanıyor; ham veri ortak alandan bir kez okunuyor
Sayaç normalizasyonu 1/32 (parça 1/32)
...
Sayaç normalizasyonu 32/32 (parça 32/32)
```

Uygulama bu sırada kapanırsa aynı dönem yeniden başlatıldığında yarım kalan
onaylı sayaç `run_id` otomatik bulunur. Başarılı request'ler tekrar gönderilmez;
yalnız eksik/hatalı request'ler ve tamamlanmamış normalizasyon parçaları sürdürülür.

## 0.1.6 onaylı sayaç görünümü ve worker ayarları

Onaylı sayaç ekranı yalnız seçilen çekimde dosyası bulunan görünümleri listeler.
Seçim alanlarında ham ve normalize satır sayıları gösterilir. Kaynak açılamazsa
dosya/şema hatasının son satırı ekran altında görünür; ayrıntı tooltipte saklanır.

Onaylı sayaç çekiminin paralelliği artık genel LÜM özet ayarından bağımsızdır:

```toml
[etl]
max_workers = 15
approved_meter_max_workers = 15
approved_meter_pending_factor = 10
```

Eski `config.toml` dosyasında yeni alanlar bulunmazsa uygulama varsayılan olarak
15 onaylı sayaç worker'ı kullanır. Bağlantı/port/429 hataları artarsa bu değer
10'a veya 8'e indirilmelidir.

Uygulama beklenmedik biçimde kapatıldığında aynı bilgisayarda kalan kilit dosyası
içindeki PID kontrol edilir. Süreç artık yaşamıyorsa kilit `.orphaned.*` adına
taşınır ve yeni çekim hemen başlayabilir. Başka bilgisayardaki kilitlerde yanlış
kilit açmayı önlemek için süre kontrolü uygulanmaya devam eder.

## 0.1.5 saatlik detay performans ayarları

Saatlik detay çekimi, aylık ve onaylı sayaç işlerinden bağımsız worker ayarına
sahiptir. Önerilen başlangıç değerleri:

```toml
[etl]
max_workers = 15
approved_meter_max_workers = 15
approved_meter_pending_factor = 10
hourly_max_workers = 15
hourly_pending_factor = 10
hourly_write_queue_size = 2
hourly_checkpoint_every = 250
```

`hourly_pending_factor`, ortak diske Parquet yazılırken HTTP işçilerinin sınırlı
bir kuyruk üzerinde çalışmaya devam etmesini sağlar. `hourly_checkpoint_every`
değerinin yükselmesi daha az Parquet/checkpoint dosyası üretir. Karşılığında ani
kapanmada son checkpointten sonraki en fazla 249 ID yeniden istenir.

Bağlantı hataları, `WinError 10048/10054`, timeout veya HTTP 429 artarsa
`hourly_max_workers` değeri 10'a, gerekirse 8'e düşürülmelidir.

## 0.1.4 arayüz ve sorgu performansı

- Sonuç tabloya geldiğinde yükleme göstergesi ve kilitli düğmeler kesin olarak
  serbest bırakılır.
- Yüzlerce kolonda pahalı olan otomatik kolon genişliği hesabı çalıştırılmaz.
  Kolonlar hızlı bir başlangıç genişliğiyle açılır ve kullanıcı tarafından
  sürüklenerek değiştirilebilir.
- **Satır limiti** ile tek sayfada 100, 250, 500 veya 1000 satır seçilebilir.
  Çok geniş tablolarda 100/250, daha dar tablolarda 500/1000 önerilir.
- DuckDB yerel sorgu paralelliği aşağıdaki ayarla kontrol edilir:

```toml
[desktop]
page_size = 250
query_threads = 8
```

`page_size` yalnız ilk açılıştaki seçimi belirler; ekrandan anlık olarak
değiştirilebilir. `query_threads`, makinenin işlemci kapasitesine göre 4–8
aralığında tutulabilir.

## 0.1.3 performans ayarları

- Dönem/veri türü/çekim seçildiğinde filtre kolonları tam tablo sorgulanmadan
  arka planda hazırlanır ve yerel şema önbelleğine alınır.
- Normal `Sorgula` yalnız mevcut sayfayı ve sonraki sayfa işaretini okur. Tam
  `COUNT(*)` taraması varsayılan olarak kapalıdır; gerektiğinde **Kesin toplamı
  hesapla (yavaş)** seçeneği açılabilir.
- Yeni çekimlerin manifestinde kolon şeması saklanır. Böylece filtre listesini
  oluşturmak için Parquet dosyalarının yeniden taranması gerekmez.
- Checkpointte bütün eski batch dosyalarının tekrar okunması kaldırılmıştır;
  manifest artımlı güncellenir.
- Küçük Parquet dosyası sayısını azaltan önerilen değerler:

```toml
[etl]
max_workers = 15
monthly_checkpoint_every = 2000
approved_meter_checkpoint_every = 100
hourly_checkpoint_every = 100
```

Mevcut `config.toml` otomatik değiştirilmez. Ağ ve servis tarafında 15 worker
sorunsuz çalışıyorsa bu değer korunabilir. Eski sürümle oluşturulan çekimlerde
ilk şema keşfi bir kez sürebilir; sonuç yerel önbelleğe alındığından sonraki
açılışlar hızlanır.

## 0.1.1 düzeltmesi

Windows'ta derin kullanıcı/temp klasörlerinde görülebilen `FileNotFoundError`
düzeltildi. Parquet/JSON/Excel atomik yazımlarında kısa geçici dosya adları ve
daha kısa yeni `run_id` değerleri kullanılır. Eski çekimler okunmaya devam eder.

Demo veri üretimi:

```text
.venv\Scripts\python.exe scripts\create_demo_data.py --root C:\Temp\LUM_DEMO
```

Ardından `config.toml` içindeki kökü aynı demo dizinine yönlendirin.

## EXE oluşturma

Windows geliştirme bilgisayarında:

```text
.venv\Scripts\python.exe scripts\build_windows.py
```

Çıktı `release/LUMDesktop/` altında **onedir** biçimindedir. Bu tercih açılışı
hızlandırır ve her çalışmada geçici klasöre unpack işlemini önler. Son kullanıcı
Python kurmaz; klasördeki `LUMDesktop.exe` dosyasını açar. Script ayrıca
`release/LUMDesktop-vX.Y.Z-windows-x64.zip` dağıtım paketini üretir. Ayrıntılı
adımlar için `EXE_DAGITIM_REHBERI.md` dosyasına bakın.

## Veri geçmişi ve silinen kayıtlar

Yenileme eski dosyayı değiştirmez. Her çalışmanın `run_id` ve
`_lum_extracted_at` alanı vardır. Böylece 1 Haziran ve 7 Haziran çekimleri ayrı
seçilebilir; “Tüm çekimler” görünümünde çekilme tarihi filtrelenerek eklenen,
değişen veya artık gelmeyen kayıtlar analiz edilebilir.

Saatlik veride varsayılan `missing` modu daha önce başarıyla çekilen detay
ID'lerini tekrar çağırmaz. Tam karşılaştırma gerektiğinde `full` modu yeni bir
çekim oluşturur.

## Güvenlik ve çalışma notları

- Kullanıcı adı/parola ortak klasöre, loga veya manifest dosyasına yazılmaz.
- SSL doğrulaması varsayılan olarak açıktır. Kurumsal CA varsa `ca_bundle`
  alanına sertifika yolu verilir; kalıcı `verify=False` kullanılmaz.
- Aynı dönem/veri grubu için ikinci ETL çalışması kilitlenir. Çöken süreçten
  kalan kilit yapılandırılan süreden sonra silinmek yerine `.stale` adına taşınır.
- Hatalı servis istekleri ayrı `errors` datasetine yazılır; başarılı ID'ler
  yeniden çekilmeden aynı `run_id` ile devam edilebilir.

Henüz URL ve gerçek yanıt şemaları eklenmediği için bu paket bir **MVP/entegrasyon
iskeleti**dir. `INPUT_NEEDED.md` içindeki örnekler tamamlandığında servis
adaptörleri gerçek ortam yanıtlarına göre son kez sabitlenmelidir.

## 0.1.9 yerel Parquet hazırlama

Saatlik çekimde Parquet ve şeması yerelde hazırlanır; kapalı dosya ortak alana
4 MiB bloklarla kopyalanır. Kopyalama ve manifest yazımı tamamlanınca yerel
parça temizlenir. İstekler mevcut sınırlı arka plan yazma kuyruğuyla devam eder.
Sıkıştırma ile kopyalama aynı yazıcıda sıralıdır; tüm dönem yerelde biriktirilmez.

Mevcut config.toml dosyanızın [etl] bölümüne ekleyin (ikinci [etl] açmayın):

```toml
hourly_local_staging = true
hourly_staging_dir = ""
```

Boş dizin Windows'ta %LOCALAPPDATA%/LUM/staging kullanır. İsterseniz yerel SSD
üzerindeki bir yolu 'C:/LUM/staging' olarak yazabilirsiniz. Ortak ağ veya
senkronize klasör seçmeyin. Diğer çekimler aynı şekilde çalışır.

Aktarım hatasında yerel Parquet ve recovery.json inceleme için korunur.
Bu sürüm bunları otomatik yeniden yüklemez; başarısız aktarım uygulamada hata
olarak döner. Korunan klasörleri inceleyip gerektiğinde manuel temizleyin.
Ani kapanma/yeniden başlatma sırasında henüz yayımlanmamış parçalar otomatik
kurtarılmaz. Tamamlanmış ortak checkpointler mevcut devam mekanizmasında korunur.
Kuyruk göstergesi yalnız bitmemiş yazma işlerini sayar; eski sürümün tamamlanmış
future kayıtlarını da sayma sorunu giderildi. Gerçek ağ hızlanması kurum ortamında
ölçülmelidir. Yerel hazırlama ortak ağ bant genişliğini artırmaz.

## 0.1.10 — İlk liste sayfalaması ve 5. ekran

Mevcut config.toml içindeki ilgili bölümlere ekleyin; aynı bölüm başlığını
ikinci defa açmayın:

```toml
[services]
approved_meter_hourly_url = "SERVIS_URL_BURAYA"

[etl]
tax_groups_page_size = 1000
approved_meter_hourly_page_size = 800
```

Eski monthly_page_size=100000 ayarı ilk VKN/grup listesini artık yönetmez.
Yeni tax_groups_page_size kullanılır. Her sayfanın ilerlemesi loglanır,
hepsi başarıyla alındıktan sonra detay çekimi başlar. İlk çağrı paralel değildir;
worker sayısı ilk liste timeout'unu çözmez. 180 saniyelik timeout servis/proxy
beklemesini gösterir, tek başına büyük yanıtın sebep olduğunu kanıtlamaz.
Notebook karşılaştırmasında dönem, meterReadingCompany filtresi, kullanıcı,
page.size ve ağ koşulları aynı olmalıdır. 1000 de timeout verirse 250 deneyin.

Veri Yönetimi > 5 — Onaylı sayaç saatlik seçin. Seçilen dönemin son tamamlanmış
veya kısmi onaylı sayaç çekiminin ham approved_meter verisi kaynak alınır.
Normalize tabloda bazı versiyonlar birleşebileceğinden o tablo kullanılmaz.
Kaynak satırdaki effectiveDate payload period alanına aynen aktarılır.
Sütun eksikse veya değer boşsa işlem durur; çekim dönemi yerine geçirilmez.
Benzersizlik anahtarı
period+version+meterId;
yalnız meterId üzerinden tekilleştirme yapılmaz. Kaynak çekimin run_id bilgisi
saatlik satırlarda _lum_source_approved_run_id olarak saklanır.

v0.1.13 ve sonrası POST isteğini JSON BODY ile gönderir; URL query parametreleri
kullanılmaz. Eski sürümlerdeki GET isteği HTTP 400 alabilir.
800 satırlık sayfa yetmezse sonraki sayfalar alınır. Worker, checkpoint ve yerel
staging ayarları 4. ekranla ortaktır. full/missing seçenekleri desteklenir.
5. ekranda kolon filtreleri, geçmiş/güncel görünüm ve sınırlı Excel aktarımı vardır.

Smoke test:
1. Uygulamayı kapatın, paketi ayrı klasöre çıkarın, mevcut config.toml'yi taşıyın.
2. Yukarıdaki alanları mevcut ilgili bölümlere ekleyin.
3. LÜM özet başlatınca logda 1000 sayfa boyutu ve ilerleyen sayfa numaralarını görün.
4. Onaylı sayaç kaynağı bulunan dönemde 5. çekimi başlatın.
5. 5. ekranda _lum_request_period, _lum_request_version, _lum_request_meter_id
   alanlarını kaynak ham kayıtla karşılaştırın. Hataları Hata Kayıtları'ndan seçin.
6. EXE kullanıyorsanız scripts/build_windows.py ile Windows'ta yeniden paketleyin;
   bu ZIP kaynak kod paketidir. Canlı servis testi kullanıcı ortamında yapılmalıdır.

Yerel doğrulama: 27 test geçti; GET gövdesi, sayfalama, farklı versiyonlar ve
missing modunda tekrar çekmeme kontrol edildi. Windows EXE bu ortamda derlenmedi.

## 0.1.11 — Onaylı sayaç tam yenileme düzeltmesi

Tüm ID'leri yeniden çek seçimi artık eski yarım çalışmaya devam etmez; yeni
run_id ile mevcut kaynak listesindeki bütün sayaç isteklerini gönderir.
Yarım kalan running çekime devam yalnız Eksik/Hatalı seçeneğinde uygulanır.
Eski çekimler silinmez. Config değişikliği gerekmez. EXE yeniden derlenmelidir.
29 yerel test geçti; canlı servise bağlanılmadı.

## 0.1.12 — Saatlik sayaç teşhisi

Log artık verili/boş/hatalı istek sayılarını ve ilk üç hata mesajını gösterir.
body.content içinde items yoksa boş kabul edilmez, şema hatası verilir.
Kaynak üçlü ve GET JSON BODY gönderimi değiştirilmedi; sunucu sözleşmesi
teşhis yanıtıyla doğrulanacaktır.

Proje klasöründen çalıştırın:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_meter_hourly.py --config config.toml --period 2026-08 --limit 3
```

Güncel script en çok 3 POST yapar; sayfa 1, boyut 800;
otomatik sayfalama/retry/yönlendirme yok.
Kaynaklar son onaylı sayaç ham çekiminden alınır, farklı dönem/versiyonlar tercih edilir.
Kullanıcı/parola terminalden alınır. TGT başlıkları ve URL raporlanmaz;
JSON listelerinde toplam uzunluk ve yalnız ilk kayıt gösterilir.
Rapor işletme verisi içerebilir; paylaşmadan önce kişisel/kurumsal alanları gözden geçirin.
Ortak alana veri/manifest yazılmaz. Script bağımsız teşhis içindir; sonuçları
arayüze veri olarak eklemez. HTTP/servis hatası, boş yanıt ve şema farkını ayırır.
JSON olmayan yanıtın ilk 2000 karakteri gösterilir.

--page-size 15 ile sayfa boyutu karşılaştırılabilir. --transport query-json-page
sadece servis sözleşmesi URL sorgusunda page JSON metni gerektiriyorsa denenmelidir;
bu seçenek varsayılan değildir ve GUI gönderimini değiştirmez.

Önceki yanlış boş kayıtlar missing modunda atlanabilir. Sebep düzeltildikten sonra
ilgili dönemi Tüm ID'leri yeniden çek ile yenileyin. Toplu çekimi teşhis öncesi
tekrar başlatmanız gerekmez. Yerel test: 31 passed. Canlı servis çağrısı yapılmadı.

## 0.1.14 — Saatlik onaylı sayaç HTTP 400 düzeltmesi ve tekrar deneme

Traceback'te `approved_meter_hourly.py` içinde `method="GET"` görülüyorsa
çalıştırılan kaynak v0.1.13 ZIP ile aynı değildir. Uygulamayı kapatıp yeni
paketi ayrı klasöre açın; mevcut `config.toml` dosyasını (ve varsa SSL CA
dosyasını) yeni klasöre kopyalayın. `.venv` klasörünü kopyalamak yerine yeni
klasörde bağımlılıkları kurun veya Windows'ta EXE'yi yeniden oluşturun.
5. ekran artık `POST` ve JSON gövdesi kullanır; HTTP 400 olursa servis
`errors/message/correlationId` alanlarını Hata Kayıtları içinde gösterir.

Veri Yönetimi'nde aynı dönemi, `5 — Onaylı sayaç saatlik` ve
`Eksik/hatalı ID'leri tamamla` seçenekleriyle başlatın. Önceden başarıyla
tamamlanan dönem+versiyon+meterId kombinasyonları tekrar çekilmez; hata
almışlar yeniden denenir. Hata Kayıtları'nda işlem olarak `Onaylı sayaç
saatlik çekimi` seçilerek kalan HTTP 400'ler incelenebilir. Servis her kayıt
için POST'u kabul etmiyorsa, mesajdaki `correlationId`,
`_lum_source_id` ve tam hata açıklamasıyla doğrulama yapılmalıdır.

## 0.1.15 — Saatlik isteğin kaynak üçlüsünü doğrulama

Bu bölüm 0.1.15 davranışını açıklar; `period` eksikliğinde durma kuralı
0.1.17 sürümünde kayıtlı onaylı sayaç istek dönemiyle değiştirildi.

5. ekran `period`, `version`, `meterId` alanlarını aynı ham onaylı sayaç
satırından alır. `period` sütunu yoksa işleme devam edilmez; çekim ayının
otomatik kullanılması önlendi. Belirli sayaçların kaynak üçlülerini yalnız
ortak klasördeki veriden görmek için proje klasöründe çalıştırın:

```powershell
.\.venv\Scripts\python.exe scripts\check_meter_hourly_sources.py --config config.toml --period 2026-06 10075464 100971350 1004127
```

Komut API'ye bağlanmaz ve kullanıcı adı/parola istemez. Yazdığı kaynak
`run_id`, saatlik hata kaydındaki `kaynak_run_id` ile aynı olmalıdır.
Kaynakta bir sayaç için örneğin period=2026-06 ve version=2026-09
görülürken hata kaydında version=2026-06 görünürse farklı kaynak çekimi
veya eski program çıktısı kullanılmış olabilir. İkisi de 2026-06 ise
EPYS o üçlü için saatlik veri olmadığını bildiriyordur; aylık onaylı sayaç
kaydının varlığı tek başına saatlik uçta kayıt bulunduğunu doğrulamaz.
Bu durumda correlationId ile servis tarafında inceleme yapılmalıdır.
