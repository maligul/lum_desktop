## 0.1.34 — 2026-11-17 (P2a: Onaylı Sayaç katalog yükleme)

- 17 Kasım watchdog izleriyle doğrulanan ekran açılışı/dönem değişimi
  katalog okumaları arka plana taşındı. Dönem/çekim seçimi bellekte yapılır.
- Tek etkin tarama, eski sonuç reddi, yeniden deneme, geçen süre ve yenileme
  düğmesi eklendi. Kaynak seçimleri worker öncesi sabitlenir; lease korunur.
- Normalizasyon/ETL ve geçmiş veriler değişmedi. P2 filtre ve P3 işleri açık.
- İlgili 37 test geçti. Tam kümede 386 geçti, orijinal pakette de bulunan
  4 test başarısız, 1 atlandı. Ayrıntı ve Windows adımları:
  docs/approved-meter-async-catalog-v0134.md.

## 0.1.33.post1 — 2026-11-12 (WinError 206 / normalizasyon onarımı)

- Windows ortak ağ yolunda 260+ karaktere ulaşan `approved_meter_normalized/generation=<uuid>/part-...` fiziksel çıktı yolu kısaltıldı; manifestteki mantıksal veri seti adı ve tam 32 karakterlik generation kimliği korundu. Eski manifest yolları okunmaya devam eder.
- Önceden `partial` kalan bir Run ID normalizasyonu başarıyla yayınlarsa eski `normalization_errors` sonucu yeni bir batch outcome ile giderilir; denetim için özgün hata Parquet kaydı silinmez. Başarısız onarımda hata çözülmüş sayılmaz.
- `scripts/retry_approved_meter_normalization.py`: varsayılan read-only önizleme, isteğe bağlı `--execute` ile yalnız yerel/SMB ham Parquet kullanarak onarım; EPYS/CAS isteği yok, orijinal Run ID aynı, FileLock ile eşzamanlılık koruması, ham dosya/batch uyuşmazlığında engelleme, request hatalarının normalizasyon hatası gibi kapatılmasını reddetme.
- Derin Windows yolu, kesilen onarım, hatalı request ve mevcut Run ID üzerinde yeni nesil yayımlama için çevrimdışı testler; gerçek DuckDB/PyArrow Windows entegrasyon testleri eklendi.

# Değişiklik Günlüğü

## 0.1.55.post3 — 2026-12-24 (EXE paketi)

- **`scripts/build_windows.py` yeniden çalışıyor.** Silinmiş `EXE_DAGITIM_REHBERI.md` dosyasını kopyalamaya çalışıp derlemenin sonunda hata veriyordu. Rehber yeniden yazıldı.
- **`LUMDesktop.exe --self-check`:** Paketlenmiş uygulamanın DuckDB, Parquet, K6 (scikit-learn), Excel, Qt ve tüm modüllerini dener. Sonucu `self_check.txt` dosyasına yazar.
  - Derleme betiği bunu otomatik çalıştırır. Bir denetim başarısızsa ZIP oluşturulmaz.
  - Ortak klasöre yazmaz, web servisine istek atmaz.

## 0.1.55.post2 — 2026-12-23 (anomalili dönemler)

- **Tesis risk listesine ve Excel'e "Anomalili Dönemler" sütunu eklendi.** Her kontrolün hangi ayda tetiklendiğini yazar, örneğin `K6: 2026-11 · K10: 2026-10, 2026-11`.
  - Ay sayısı ("Anomalili Ay") eskisi gibi duruyor.
  - Eski sonuçlarda bu sütun boş görünür. "Ağırlıklarla yeniden skorla" ile doldurulabilir.

## 0.1.55.post1 — 2026-12-23 (ağırlığı 0 olan kontroller atlanıyor, gece saatleri hızlandı)

- **"Gece saatleri hazırlanıyor" adımı dakikalarca sürüyordu.** K1'in bulduğu binlerce sayaç sorguya tek tek liste olarak yazılıyordu. DuckDB böyle bir listeyle çok yavaş çalışıyor: 3.000 sayaç, 30 milyon satırda 64 sn. Liste artık tablo olarak bağlanıyor: 0,2 sn.
- **Ağırlığı 0 olan kontroller çalıştırılmıyor.** Bunlar K1–K4, K7–K10 ile K5/K6'dır. Atlananlar sonuçta `ağırlığı_0` olarak listelenir. K1 atlanınca gece saatleri adımı da boş geçer.
  - Böyle bir sonucu, atlanan kontrolün ağırlığını artırarak "Ağırlıklarla yeniden skorla" ile skorlamak artık açık bir uyarı veriyor. O kontrolü görmek için Çalıştır ile yeniden hesaplamak gerekiyor. Değişkenler önbellekten okunduğu için bu yeniden hesaplama da hızlı.

## 0.1.55 — 2026-12-23 (değişken önbelleği)

- **Risk analizi hesaplanan değişkenleri bu bilgisayarda saklıyor.** Konum: `<yerel önbellek>/risk/_features`, en son kullanılan 120 dosya.
  - Aynı aylar yeniden çalıştırılınca (ağırlık, eşik, seviye ya da K10 referansı değişse de) değişkenler okunur, yeniden hesaplanmaz. Bu en uzun adımdı: ay başına 1,5–5 dakika.
  - Yeni bir çekim, sürüm ya da değişkeni etkileyen bir ayar değişirse o ay yeniden hesaplanır. Değişkeni etkileyen ayarlar: gece saatleri, değer/güç sütunları, şehir sütunu, güneş kaynak adları, güç toleransları.

## 0.1.54 — 2026-12-23 (21 dağıtım bölgesi, K10 düzeltmesi)

Plan: `docs/superpowers/plans/2026-12-23-lum-v0154-distribution-regions-k10-fix.md`. Kılavuz: `GUNCELLEME_v0.1.54.md`.

- **21 dağıtım bölgesi:** OSB'ler, BÖLGE MÜDÜRLÜKLERİ (iletim) ve diğer küçük okuyan kurumlar kurum üzerinden eşlenir: kurum ID → onaylı sayaçta (Ekran 2) bu kurumun en sık şehri → Ekran 2'de o şehrin (ED)'si.
  - Kurumun Ekran 2'de satırı yoksa sayacın şehri ya da kurum adındaki şehir kullanılır.
  - Şehirler İ/I farkına dayanıklı karşılaştırılır.
  - Yeni sütun "Dağıtım Bölgesi (ED)". K2 akran grupları ve K10 referansları bölge bazında.
- **K10:** karşılaştırma kW başına saatlik üretimle (kapasite faktörü) yapılır.
  - Referanslar dağıtım bölgesi bazında.
  - Çatı santrallerinin referansı seçilebilir: **arazi profili** (varsayılan) ya da **çatı profili**. Arazi santralleri her zaman araziyle karşılaştırılır.
  - Bölge özetinde "Araziye göre seviye" (çatı ÷ arazi, kW başına).
  - Türkiye geneli referans da en az 5 santral istiyor.
  - Gerekçe metni "kW başına üretim %…" diyor.
- `diagnose_risk`: bölge eşleme satırı, sınıf bazında ortanca kapasite faktörü ve araziye göre seviye, bölge bazında çatı ÷ arazi.

## 0.1.53.post1 — 2026-12-23

- Eşleştirme tanısı raporu, Windows yeni yazılan klasörü kısa süre tuttuğunda (WinError 5, antivirüs/dizin oluşturucu) birkaç kez yeniden deniyor; testte görülen `PermissionError` buydu.

## 0.1.53 — 2026-12-23 (Güneş baz profili K10, ayarlanabilir eşikler, sapma filtresi)

Plan: `docs/superpowers/plans/2026-12-23-lum-v0153-solar-baseline-thresholds.md`. Kılavuz: `GUNCELLEME_v0.1.53.md`.

- **K10 Güneş baz profili:** her güneş santrali, sayaç okuyan kurumunun arazi tipi güneş santralleriyle **gün ve saat bazında** (kapasite faktörü) karşılaştırılır; kurumda 5'ten az arazi santrali varsa Türkiye geneli kullanılır.
  - Seviye sapması iki yönde de bulgu sayılır (varsayılan %30); saatlik biçim benzerliği 0,70'in altındaysa da bulgu.
  - Kurum özeti: yeni sekme ve Excel'de "Güneş Baz Profili" sayfası.
  - K10 yalnız baz değeri olan güneş santrallerinin skoruna girer.
- **Bulgularda `deviation` (sapma oranı):** K2, K4, K9 ve K10 için.
- **Yeni eşikler:** `k2_min_deviation`, `k4_min_deviation` (z eşiğine ek, varsayılan 0 = kapalı).
- **Ayarlar penceresi:** bölümlere ayrıldı; K2/K4 en az sapma, K9, K10, K5, K6 eşikleri eklendi; oranlar % olarak gösterilir.
- **Risk listesi ve Bulgular'da anlık filtre:** "Kontrol" ve "En az sapma %" ile süzme; yeniden çalıştırma gerekmez.
- `diagnose_risk --run`: K10 referans sayıları (kurum / Türkiye geneli, arazi santral sayısı, kurum profili olan kurumlar) ve K10 seviye / biçim ayrımı.

## 0.1.52.post5 — 2026-12-23 (mükerrer saat tanısı sonucu)

- **Saatlik veri artık sayaç başına ayıklanıyor (çift sayım hatası):** aynı sayaç farklı kaynak kimlikleriyle geliyordu. 08.12 ve 21.12 çekimleri farklı detay kimlikleri taşıyordu; Ekran 1'de iki satırı olan sayaçlar iki kez isteniyordu. Bu yüzden 2026-11 üretimde 2.081 sayacın 1,5 milyon saati 2–4 kez sayılıyordu: risk analizi, Analiz ekranı raporları ve Ekran 4 görünümü dahil. Artık her sayaç için en son çekim ve onun tek kaynak kimliği alınıyor. Sayaç anahtarı sırasıyla uniqueId, eic, meterEic, meterId; anahtarı olmayan satırlarda eski kural (kaynak kimliği başına son çekim) geçerli.
- **Risk sonuçları "çalışıyor"da takılı kalmıyor:** program kapanınca yarım kalan sonuç "yarım kaldı", beklenmeyen hata "hata" olarak görünür.

## 0.1.52.post4 — 2026-12-23

- **Arazi santralleri analize hiç girmiyordu (hata):** tesisat no'lu santrallerde Sayaç ID ve EIC boş geliyor. Sayaç anahtarı boş kaldığı için bu satırlar atılıyordu (Ekran 1 ve Ekran 4). Anahtar artık sırayla EIC, Sayaç ID, uniqueId (tesisat no); `meter_key = unique_id`, sınıf = arazi.
- **Yeni `scripts/diagnose_duplicates.py`:** mükerrer saat tanısı, salt okunur. Gösterdikleri:
  - çekimler,
  - ham veride aynı sayaç-saatin hangi yolla çoklandığı (aynı çekim / farklı çekim / farklı kaynak kimliği),
  - analizin gördüğü veride kalan çoklamalar ve çoklu satırlar arasında farklı olan sütunlar,
  - en çok satırı olan sayaçlar,
  - bu sayaçların Ekran 1 ve Ekran 5 karşılığı.

## 0.1.52.post3 — 2026-12-22 (gerçek veri çıktısı 22.12 16:39)

- K6: tüm ayı sıfır olan sayaçlar K6'ya girmiyor (`sıfır_ay`); bunları K8 zaten buluyor. Gerçek veride 789 tüketim ve 389 güneş sayacının hepsi K6'da da bulgu çıkıyordu.
- K6: aynı eksik değişken kalıbı için genel model artık bir kez kuruluyor; önceden her küçük kaynak grubu için ayrı ayrı kuruluyordu (gerçek veride K6 16 sn'den 204 sn'ye çıkmıştı).
- K9: en yüksek saat ÷ güç ≥ 100 olan bulguların nedenine "birim ya da güç kaydı hatası olabilir" notu ekleniyor.
- diagnose_risk: Ekran 1'de tesisat no'lu (40Z olmayan) üretim sayısı; ayın saatinden fazla saati olan sayaçlar (aynı saatte birden çok kayıt).

## 0.1.52.post2 — 2026-12-22

- K9: "tavan saati" (kırpma izi) yalnız üretimde. Kullanıcı bilgisi: LÜM tüketimi kırpılmaz, Ekran 5 ile aynıdır. Tüketimde sözleşme gücü aşımı doğrudan bulgudur.

## 0.1.52.post1 — 2026-12-22 (gerçek veri çıktısı 22.12 15:18)

- **Üretim sınıfı (çatı/arazi) artık değerin 40Z kalıbına göre:** sözlükte uniqueId `eic`'e kuralsız bağlı olduğu için her santral "çatı" görünüyordu; kapsam filtresi zaten kalıba bakıyordu.
- **K6:** bir değişkeni boş olan satırlar artık atlanmıyor, o değişken olmadan kurulan modelle skorlanıyor ("… (önceki aya oran olmadan)"). Önceki ay toplamı olmayan yeni sayaçlar ve tüm ay sıfır olanlar bu gruba giriyor (gerçek veride 11.896 satır). Değer yine hiçbir zaman doldurulmuyor.
- **diagnose_risk:** güç üstü sayaçlar için "en yüksek saat ÷ güç" dağılımı, okuyan kurum kırılımı ve 5 örnek (birim hatası mı, gerçek aşım mı); üretim sınıfı sayıları.
- İlerleme çubuğunda K6'dan sonraki adımlar ayrı yazılıyor (gece saatleri, kayıt).

## 0.1.52 — 2026-12-22 (Güç sınırı K9, gerçek veri düzeltmeleri, yeniden skorlama)

Plan: `docs/superpowers/plans/2026-12-22-lum-v0152-power-and-fixes.md`. Kılavuz: `GUNCELLEME_v0.1.52.md`.

- **K9 Güç sınırı:** üretim kurulu gücün, tüketim sözleşme gücünün üstünde olamaz. LÜM EPYS'te güçte kırpılır, Ekran 5 ham veridir. Yeni değişkenler: `over_power_hours`, `over_power_kwh`, `cap_hours` (tavan = kırpma izi). K9 yalnız gücü bilinen sayaçların skoruna girer.
- Ekran 1 · Usulsüzlük artık yerele kopyalanıyor (gerçek veride 572 sn paylaşımdan okunuyordu).
- K6 atlananlarında `eksik_ayrıntı`: hangi sınıfta hangi değişkenin kaç satırda boş olduğu.
- Kaydedilmiş sonucu yeni ağırlıklarla yeniden skorlama (`rescore`; sayfada "Ağırlıklarla yeniden skorla"). Bulgular ve veri yeniden okunmaz. `run.json` K5/K6'nın çalıştığı türleri tutar.
- `diagnose_risk.py --run`: tür başına güç sınırı dağılımı ve K9.

## 0.1.51 — 2026-12-22 (Risk Analizi Faz 2: K5, K6, Excel 6 sayfa)

Plan: `docs/superpowers/plans/2026-12-22-lum-v0151-risk-phase2.md`. Kılavuz: `GUNCELLEME_v0.1.51.md`.

- **Bölge düzeltmesi:** bölge = sayaç okuyan kurum (dağıtım bölgesi). Ekran 2 `region` (her kayıtta TR1) kullanılmıyor; akran grubunun coğrafi düzeyi şehir. `region_columns` yerine `city_column`; eski anahtar okunmaya devam eder.
- **K5 Usulsüzlük benzerliği:** Ekran 1 · Usulsüzlük'teki VKN + Grup'ların sayaçlarının kayıt ayındaki değişimi, önceki 3 aya göre; kaydı olmayan ve benzer değişim gösteren sayaçlar işaretlenir. Geçmiş aylar ayrı bir tabloda tutulur ve skorlanmaz.
- **K6 Isolation Forest:** tür × kaynak × sınıf başına model (küçük gruplar tür × sınıf modeline düşer), en aykırı %2, neden = en büyük 3 sapma.
- Yeni değişken `mom_ratio` (Ekran 1 ay / önceki ay).
- K5/K6 risk skoruna yalnız çalıştıkları türde girer.
- Usulsüzlük karşılaştırması (sekme + Excel sayfası) ve Model İstatistikleri sayfası.
- `scikit-learn` ve `openpyxl` bağımlılıklara eklendi; EXE paketi ikisini içerir.
- `diagnose_risk.py`: aylık veri kapsaması (son 13 ay; Ekran 1/4/5 ve usulsüzlük kayıt sayısı), `--run` ile K5 geçmiş ayları, usulsüz tesis eşleşmesi, K5 ve K6.

## 0.1.50.post1 — 2026-12-22 (Ekran 5 grubu düzeltmesi, güneş saat profili)

- **Hata düzeltmesi:** Ekran 5 çekimi `approved_meter_hourly_other` grubuna yazıyor; v0.1.50'nin onaylı sayaç risk kaynağı, yerel önbellek penceresi ve okuma hızı tanısı eski `approved_meter_hourly` grubuna bakıyordu. Artık güncel grup kullanılıyor; bir dönemde güncel grupta çekim yoksa eski gruba bakılıyor. Alan listesinde eski grubun etiketi "(eski grup)" oldu.
- `diagnose_risk.py --run`: **Güneş saatlik profili** bölümü eklendi. Güneş santrallerinin yerel saate göre ortalama üretimini ve gece saatlerinde veriş görülen sayaç-saat sayısını yazar. 21.12 denemesinde K1 güneş santrallerinin ~%8'inde tetiklendi; bu bölüm saat damgalarının yerel saatle hizalı olup olmadığını (tepe 11–14 arası olmalı) gösterir.

## 0.1.50 — 2026-12-21 (Yerel önbellek · onaylı sayaçla risk · arazi/çatı kapsamı)

Plan: `docs/superpowers/plans/2026-12-21-lum-v0150-local-mirror.md`.

- **Yerel önbellek:** Tamamlanmış çekimlerin dosyaları bu bilgisayara bir kez, sırayla kopyalanır. Analiz, Risk Analizi, saatlik ekranlar, Veri Modeli ve eşleşme kontrolü yerel kopyayı okur; kopyası olmayan dosya ağdan okunur. 21.12 ölçümü: ağdan okuma ~1 MB/sn ve dosya başına ~0,4 sn; kopya ~2 MB/sn (saatlik tüketim ayı 2,3 dk); yerel okuma 0,2 sn.
  - Yarım kopya hiç kullanılmaz. İptal edilen kopyalama kaldığı dosyadan devam eder. Manifesti değişen çekimin kopyası yenilenir. Ortak klasöre yazılmaz.
  - Risk Analizi her dönemden önce, Analiz ekranı her rapordan önce gerekli çekimleri yerele alır (ilerleme çubuğunda MB).
  - Durum çubuğunda **Yerel önbellek…** penceresi: kullanım, seçili dönemleri önceden yerele alma, temizleme. Sınır `[desktop] mirror_max_gb` (varsayılan 20 GB); aşılırsa en uzun süredir kullanılmayan çekimler, çöpe giden çekimlerin kopyalarıyla birlikte silinir. `mirror_enabled = false` ile kapatılır.
- **Risk Analizi – Veri kaynağı:** "LÜM saatlik (Ekran 4)" (değişmedi) veya **"Onaylı sayaç saatlik (Ekran 5)"**. Onaylıda üretim = kayıplı veriş, tüketim = kayıplı çekiş (MWh → kWh). Güç, VKN, grup, kurum ve kaynak türü LÜM'den (Ekran 1) aynı EIC ve dönemle alınır. Yalnız 40Z'li sayaçlar. Onaylıda olup LÜM'de hiç olmayan EIC'ler sayılır. Dönemsel sıçrama ve kurum sayısı karşılaştırması iki kaynakta da Ekran 1 aylık toplamlarıyla yapılır.
- **Risk Analizi – Üretim kapsamı:** Tümü / Yalnız arazi (tesisat no'lu) / Yalnız çatı (40Z). Akran karşılaştırması tesis sınıfını her zaman ayırır (kurum × kaynak × sınıf × bölge), arazi tesisi çatı tesisleriyle karşılaştırılmaz. Listede ve Excel'de "Tesis Sınıfı" sütunu.
- Tanılar: `diagnose_read_speed.py` yerel önbellek kullanımını ve tablo başına "yerelde x/y dosya"yı yazar. `diagnose_risk.py --run --mirror` önce dönemi yerele alır (yalnız bu bilgisayara yazar).

## 0.1.49.post3 — 2026-12-21 (Okuma tanısına yerel kopya ölçümü)

- `diagnose_read_speed.py`: saatlik tablolarda iki adım daha var. **5 yerel kopya**, en büyük dosyaları (en fazla 300 MB) yerel önbelleğe kopyalar; hızı (MB/sn) ve tablonun tamamının kopyalanma süresi tahminini yazar. **6 yerel dar okuma**, aynı okumayı yerel kopyalarda yapar. Kopyalar sonra silinir; ortak klasöre yazılmaz. Amaç, saatlik veriyi bir kez yerele alıp analizi oradan yapmanın ne kadar kazandıracağını ölçmek.

## 0.1.49.post2 — 2026-12-21 (Saatlik okuma: ay tamamen belleğe alınmasın)

- **Kök neden düzeltmesi:** Saatlik tablolarda "her kaynağın en son çekimi" görünümü (`latest_per_source`), DuckDB'nin ortak alt sorguyu önce **bütünüyle belleğe almasına** yol açıyordu. Bir aylık Ekran 4 için bu, yaklaşık 66 milyon satırın bütün sütunları demek. 21.12'de risk tanısında satır sayımı bile 15 dakikada bitmedi. Alt sorgu artık `NOT MATERIALIZED`: her sorgu dosyalardan yalnız gereken sütunları okur. Bu düzeltme saatlik ekranları (Ekran 4/5), Analiz ve Risk Analizi'ni de hızlandırır. Regresyon testi eklendi.
- Yeni salt okunur tanı: `scripts/diagnose_read_speed.py`. Bir dönemin tabloları için çekim, dosya, boyut ve satır sayısını, ardından süre sınırlı dört okuma adımını ve tahmini MB/sn değerini yazar.

## 0.1.49.post1 — 2026-12-21 (Risk tanısı/hesabı takılmasın)

- Değişken tablosu artık pencere fonksiyonu kullanmıyor. Saatten saate değişim (`lag`), bir aylık ~66 M saatlik satırın tamamını sıralayıp bellekte tutmayı gerektiriyordu. 21.12'de `diagnose_risk.py --run` 2 saatte bitmedi. Hesap artık yalnız gruplama: `mean_abs_change` sütunu boş kalıyor; Faz 1 kontrollerinin hiçbiri onu kullanmıyor.
- `diagnose_risk.py` her satırı üretildiği anda, geçen süreyle birlikte yazar. `--run` adımlarının her biri en fazla `--timeout-min` dakika sürer (varsayılan 15); süreyi aşan adım "zaman aşımı" yazar ve atlanır. İlk adım Ekran 4 satır sayısıdır.

## 0.1.49 — 2026-12-21 (Risk Analizi Faz 1)

Tasarım: `docs/superpowers/specs/2026-12-21-lum-risk-analysis-design.md` · Plan: `docs/superpowers/plans/2026-12-21-lum-v0149-risk-analysis-phase1.md`.

- Yeni **8 Risk Analizi** ekranı. Dönem aralığı ve tür (üretim/tüketim/ikisi) seçilir, kontrol ağırlıkları ayarlanır, Çalıştır. İlerleme çubuğu; **İptal** hemen durdurur; **Güvenli durdur** çalışan dönemi bitirip durur, biten dönemler "kısmi" sonuç olarak kalır. Önceki sonuçlar yeniden açılır.
- **Değişken tablosu (sayaç-ay):** Ekran 4 saatlikten ortalama/maks/min/std, değişkenlik, sıfır saat oranı (güneşte gündüz saatleri), saatten saate değişim, gece veriş saati ve payı, kapasite faktörü, kW başına değer, en yüksek saatin güce oranı. Güç eksikse Ekran 1 aylıktan; bölge/şehir Ekran 2'den.
- **Kontroller:** K1 gece güneş üretimi, K2 akran sapması (kurum × kaynak × bölge; az tesisli grupta daha geniş gruba geçer), K3 dönemsel sıçrama (önceki ay ve geçen yılın aynı ayı), K4 grup içi sapma (VKN + Grup), K7 kurum bazında sayaç/VKN-grup sayısı sıçraması, K8 sıfır saat oranı. Her bulgu Türkçe neden cümlesi taşır.
- **Risk skoru** 0–100: uygulanabilen kontrollerin ağırlıklı ortalaması (her kontrol için dönemlerdeki en yüksek skor); seviyeler Düşük/Orta/Yüksek/Çok Yüksek. Listede tetiklenen kontroller ve en güçlü üç neden.
- Sekmeler: Tesis risk listesi (arama; seçilen tesisin nedenleri ve aylık grafiği), VKN-Grup özeti, Kurum bulguları, Bulgular.
- **Excel:** Genel Özet (ayarlar dahil), Tesis Risk Listesi, Saatlik Anomaliler (gece veriş saatleri), VKN-Grup Analizi, Kurum Bulguları.
- Ayarlar: `config.example.toml` içinde isteğe bağlı `[risk]` bölümü (eşikler, ağırlıklar, gece saatleri, güneş değerleri, sütun adları); ekrandaki **Ayarlar…** yalnız o çalıştırma için değiştirir.
- Yeni tanı: `scripts/diagnose_risk.py` (salt okunur): kaynak türü değerleri, güç sütunu doluluğu, bölge kapsaması, `--run` ile tek dönem denemesi.

## 0.1.48.post1 — 2026-12-21 (Boş dönem varsayılan olmasın)

- Analiz ekranı ve `diagnose_analysis.py` artık yalnız **satırı olan** dönemleri listeler; varsayılan dönem, verisi olan en yeni dönemdir. 21.12 tanısında satırsız bir `2027-09` çekimi varsayılan dönem olmuş ve her şey "veri yok" görünmüştü. Tanı, yok sayılan satırsız çekimleri ayrıca yazar.

## 0.1.48 — 2026-12-18 (Kayıtlı raporlar, grafik, sayaç kartı — BI Faz 3)

Plan: `docs/superpowers/plans/2026-12-18-lum-v0148-reports-charts-card.md`.

- **Raporlar ▾** menüsü: Aç…, Kaydet, Farklı kaydet…, Sil. Kişisel (bu bilgisayar) veya ortak (ekip) kayıt; ortak raporun üzerine yalnız sahibi yazar ve yalnız sahibi siler. Rapor dosyasında veri yok, yalnız tanım var. Açılan raporda artık bulunmayan alanlar raftan çıkarılır ve uyarı satırında listelenir.
- **Grafik** sekmesi: sütun veya çizgi; yatay eksen Satırlar'daki alan(lar), seriler sayısal değerler (en fazla 500 değer, 12 seri). *Dışa aktar → Grafiği PNG kaydet*.
- **Sayaç kartı:** Okuyan kurum, perakende şirket, tesis grubu, VKN, tesis tipi gibi dönemlik sayaç bilgisi, onu taşımayan tablolara (Ekran 2, 4, 5, 6) aynı dönemin Ekran 1 kaydından verilir (önce Aylık Tüketim, sonra Aylık Üretim; sayaç kimliği, yoksa EIC ile). Bir sayacın aynı dönemde iki değeri varsa en küçüğü alınır ve uyarı sayıyı söyler; satırlar çoğalmaz. Kaynak tablolar ve sırası: *Veri Modeli → ★ Ortak alanlar → Sayaç kartı…*
- Filtre penceresinde **Değerleri getir**: alanın değerleri (en fazla 500) listelenir, seçilenler filtreye yazılır.
- Sonuç tablosunda sütun başlığına tıklayınca sıralama (ikinci tık ters).
- Birim dönüştürülen değerin sütun adı da birimi gösterir ("… → MWh").
- Tanı (`diagnose_analysis.py`): bu dönemde verisi olmayan tablolar tek satırda; sayaç kartı tabloları ve (`--run`) dönem içinde çift değerli sayaç sayısı; kayıtlı rapor sayıları.

## 0.1.47 — 2026-12-18 (Yeni Analiz ekranı — BI tasarımı Faz 2)

Tasarım: `docs/superpowers/specs/2026-12-15-lum-bi-workspace-design.md` §7.3 · Plan: `docs/superpowers/plans/2026-12-18-lum-v0147-analysis-workspace.md`.

- **7 Analiz** ekranı yeniden yazıldı. Solda alan listesi (★ ortak alanlar, ardından her tablo; arama; teknik alanlar gizli). Alan çift tıklanır ya da rafa sürüklenir: ölçüler **Değerler**'e, diğerleri **Satırlar**'a. Sağ tık: Satırlara / Sütunlara / Değerlere / Filtreye ekle, Hesaplanan alan.
- **Tablolar arası birleştirme kendiliğinden:** farklı tablolardan değer seçilince her tablo ortak alan düzeyinde ayrı özetlenir ve yan yana konur; satır çoğalması olmaz. Bir tablo bir boyutla kırılamıyorsa (ortak alan bağlı değil, sütun o dönemde yok, aylık tablo saate inemez) değerleri boş kalır ve sarı uyarı satırı nedenini söyler.
- **Filtre:** ortak alan filtresi bütün tablolara, bir tablonun kendi alanına konan filtre yalnız o tabloya uygulanır (çipte "yalnız …"). **Değer filtresi** (değer çipine sağ tık): ör. "Σ Onaylı boş" → LÜM'de olup onaylıda olmayan sayaçlar.
- **Hesaplanan alan:** özet düzeyi (`[Σ Üretim] - [Σ Onaylı]`) veya satır düzeyi (tek tablo, alan adlarıyla); Türkçe Excel formül dili.
- **Pivot:** Sütunlar rafındaki alan sütunlara açılır (en fazla 200 değer; fazlasında uyarı, pivotsuz sonuç).
- **Birim:** kWh/MWh karışınca uyarı; değer çipinden birim dönüştürülür (Wh/kWh/MWh/GWh).
- **Zaman kademesi:** Dönem → yıl; saat → gün/ay/yıl (zaman çipine sağ tık).
- Saatlik tablolar otomatik çalışmaz: **Çalıştır** / **İptal**. Diğer raporlar raf değişince kendiliğinden çalışır.
- **Dışa aktar:** Excel, CSV, Parquet, Ortak klasöre yayınla.
- Kaldırıldı: eski 5 sekmeli analiz ekranı ve hazır paketler (1+2, 4+5). Eski kayıtlı analizler diskte durur (Faz 4 veri hazırlama modunda yeniden kullanılacak).
- **Hata düzeltmesi:** `month` eşleşme kuralı `2026-11` biçimindeki dönem metnini boş sayıyordu; Dönem ortak alanıyla eşleşme kontrolü artık doğru çalışır.
- Veri Modeli: eşleşme kontrolü sonucu pencere kapansa da durum satırında kalır, **Son sonucu göster** ile yeniden açılır.
- Yeni tanı: `scripts/diagnose_analysis.py` (salt okunur).

## 0.1.46.post3 — 2026-12-18 (EIC kuralı sıkılaştırıldı)

- **EIC kuralı** artık yalnızca geçerli EIC biçimini kabul eder: `40` + harf + 13 karakter (toplam 16). 18.12 eşleşme raporunda `4000799438` gibi 10 haneli tesisat numaraları "40 ile başladığı" için EIC sayılıyordu (üretimde "yalnız solda" 462 değerin kaynağı). Kural adı aynı kaldığı için kayıtlı bağlar değişmeden yeni davranışı kullanır.
- Tanı raporunda aynı şüpheli neden bir sütun için iki kez yazılmıyor.

## 0.1.46.post2 — 2026-12-17 (Veri Modeli: fare tekerleği hatası)

- **Hata düzeltmesi:** Veri Modeli ızgarasında fare tekerleği, imlecin altındaki rol / anlamsal tür / toplama listesinin değerini değiştiriyordu; ızgarayı kaydırmak fark edilmeden tanımları bozuyordu. Listeler artık tekerleği yok sayar, tekerlek ızgarayı kaydırır.
- **Önerileri kabul et** artık "kaldırılacak" işaretli satırlarda da çalışır: yanlış kaydedilmiş bir tanımı tek kayıtta öneriye döndürmek için satırları seçip *Tanımı kaldır* → *Önerileri kabul et* → *Kaydet*.
- Tanı raporuna **Şüpheli tanımlar** bölümü: birbiriyle çelişen rol / anlamsal tür / toplama birleşimlerini listeler (ör. Zaman rolünde "fiyat", Boyut rolünde "toplam").

## 0.1.46.post1 — 2026-12-17 (Veri Modeli düzeltmeleri)

- Yeni eşleşme kuralı **EIC (yalnız 40 ile başlayan)**: değer 40 ile başlıyorsa EIC olarak kullanılır, başlamıyorsa (tesisat no) anahtar boş kalır ve hiçbir şeyle eşleşmez. Öneri: Ekran 1 ve Ekran 4 üretimde `uniqueId`, kayıt red tablosunda `uniqueId/eic` bu kuralla **EIC** ortak alanına bağlı.
- `version` önerisi Boyut yerine **Zaman / Dönem / yok** (düzeltme ayı).
- Tanı raporu (`diagnose_data_model.py`) artık öneriden farklı her sütunu ve hangi özelliğin farklı olduğunu listeler.
- `test_tls_x509_strict.py`: openssl ayar dosyasını bulamayan Windows kurulumlarında (Anaconda) test kendi boş `openssl.cnf` dosyasını kullanır; openssl yine çalışamazsa hata yerine nedeniyle atlanır.

## 0.1.46 — 2026-12-17 (Veri Modeli ekranı — BI tasarımı Faz 1)

Tasarım: `docs/superpowers/specs/2026-12-15-lum-bi-workspace-design.md` · Alan bilgisi: `docs/lum-veri-bilgisi.md`.

- **Veri Modeli** ekranı "Sütun Sözlüğü"nün yerini aldı: solda tablolar (Ekran 1, 2, 4, 5, 6 ve hataları), sağda seçili tablonun **tüm sütunları tek ızgarada** (ham sütun, tip, durum, görünen ad, rol, anlamsal tür, toplama, birim, ortak alan, açıklama). Düzenlemeler tablo başına bekler, tek **Kaydet** hepsini tek kilitte yazar; başkası araya girerse uyarır, değişiklikleriniz korunur.
- **Öneri listesi:** 17.12 açıklamalarınız ve şema dökümünden 17 tabloda 455 sütun için hazır tanım (gri italik). "Önerileri kabul et" seçili satırları (seçim yoksa tümünü) işaretler.
- **Ortak alanlar:** sayaç, EIC, detay kaydı, VKN, tesis grubu (VKN + Grup No, bileşik), okuyan kurum, perakende şirket, tesis tipi, kaynak türü, dönem, saat. Yeni alan eklenebilir. Sütun bağı çift tıkla (parça ve kural seçilebilir); bir sütun bir ortak alanın **etiketi** (adı) olarak işaretlenebilir.
- **Eşitleme kuralları:** `meter_id` (sayı/metin farkı), `vkn` (baştaki sıfırlar), `text_id`, **`eic_to_meter_id`** (40Z… → sayaç ID).
- **Eşleşme kontrolü:** iki tablonun ortak alan değerleri ne kadar tutuyor (eşleşen, yalnız solda/sağda, örnekler) veya aynı tabloda iki sütun kuralla aynı mı (ör. EIC → Sayaç ID ↔ meterId).
- **Geçmiş / geri al** sütun bazında korunuyor. Sözlük dosyası eski sürümlerle uyumlu (schema 1); ortak alanlar `metadata/common_fields.json`.
- Tanı: `scripts/diagnose_data_model.py` (salt okuma).

## 0.1.45.post1 — 2026-12-15 (Sertifika düzeltmesi + v0.1.45 geri yüklendi)

- 15.12 "SERTİFİKA DÜZELTMESİ" eski dosya tabanından hazırlanmıştı ve `config.py`, `api/client.py`, `config.example.toml` içindeki v0.1.45 parçalarını geri almıştı: `hourly_adaptive_max_workers`, `hourly_read_timeout_seconds`, `not_found_error_codes`, sayfa boyutu doğrulaması ve `ApiClient.read_timeout`. Sonuç: Ekran 1, 4 ve 5/6 saatlik çekimleri `AttributeError` ile düşüyordu (14 test). Sertifika değişiklikleri (`extra_ca_certs`, `x509_strict`, `api/tls.py`, birleşik CA paketi) korunarak v0.1.45 geri getirildi.
- Hız testi (`epys_latency_probe.py`) uygulamanın `TlsAdapter`'ını kullanır; `x509_strict = false` VPN'de de geçerli.

## 0.1.45 — 2026-12-14 (Ekran 4 hızı: uyarlamalı paralellik, takılma kesici; "veri yok" durumu)

Kanıt (14.12): 41 dakikalık çekim dökümünde istek thread örneklerinin %91'i EPYS'in yanıtını bekliyordu. Ham yanıt testi (`scripts/epys_latency_probe.py`): tüketim saatlik servisi aynı 720 satır için üretimden 11 kat yavaş (ortalama 2,4 sn, 12 sn'ye kadar takılma); tüketimde 92.444, üretimde 37.759 ID var. ~5 paralelde ortalama yanıt yalnız %13 uzarken iş hacmi ~4,4 kat artıyor. Sayfa boyutu 2000, 15 ve 100'den hızlı (15'te tek ID 205 sn'ye çıktı).

- **Uyarlamalı paralellik (Ekran 4):** `hourly_max_workers` ile başlar, saniyede tamamlanan istek sayısı arttıkça `hourly_adaptive_max_workers` (varsayılan 30) sınırına kadar 4'er yükselir; artış durursa bir adım geri çekilip bekler, iki 429/5xx/zaman aşımında %30 düşer. Gönderilen iş sayısı = paralellik (kuyrukta bekleyen yok). İlerleme satırı ve manifest paralelliği, istek başına süreyi ve iş hacmini gösterir.
- **Takılma kesici:** saatlik istekler `hourly_read_timeout_seconds` (30 sn) içinde yanıt vermezse beklenmez; ID çekimin sonunda normal zaman aşımıyla bir kez daha denenir, yine olmazsa hata. İş parçacığına özel zaman aşımı (`ApiClient.read_timeout`), diğer ekranlar etkilenmez.
- **"Veri yok" durumu:** EPYS `(VAL)LUY-154` (grup verisi bulunamadı) ve `(VAL)LUY-389` (saatlik detay kaydı bulunamadı) yanıtları — yalnız yanıttaki tüm hata kodları bu listedeyse — `not_found` durumu olur: hata sayılmaz, çekimi `partial` yapmaz, yeniden istenmez; Hatalar ekranında satırı korunur, `error_kind = veri_yok` ile filtrelenir (gerçek hatalar `hata`). Liste `etl.not_found_error_codes` ile değiştirilebilir. Ekran 1 ve 4.
- **Sayfa boyutu sınırı:** `etl.hourly_page_size` 1.000–10.000 dışında ise uygulama açılmaz (RCORE-1042).
- Her istek süresi checkpoint sonucuna yazılır; tanı raporu v3: istek süresi, paralellik özeti, "veri yok" sayımı.
- `config.example.toml`: `hourly_max_workers = 20`, yeni `hourly_adaptive_max_workers`, `hourly_read_timeout_seconds`, `not_found_error_codes`.
- Hız testi v2: sayfa boyutu modu; eşzamanlılık yorumu ortalama süre ve iş hacmine göre.

## 0.1.44.post1 — 2026-12-10 (İzleyici düzeltmesi, tanı raporu eklemeleri)

- `watch_lum_ui.py` zamanlama sarmalayıcısı Qt sinyal argümanını (`currentIndexChanged(int)`) `source_changed`'e geçiriyordu; uygulama izleyiciyle açıldığında Üretim/Tüketim, dönem ve çekim değişiklikleri `TypeError` ile hiç uygulanmıyordu (Ekran 1, 3, 4, Hatalar). Sarmalayıcı artık fonksiyonun kabul ettiği argüman sayısını korur; `source_changed` de fazladan sinyal argümanlarını yok sayar. Normal (EXE/izleyicisiz) açılış etkilenmiyordu.
- Tanı raporu: sayfa boyutu ayarları başlıkta; `meterId` sütunu bazı checkpoint'lerde tamamen yoksa (v0.1.44 öncesi yazıcı hatası) dönemin yeniden çekilmesi uyarısı.

## 0.1.44 — 2026-12-10 (Düzeltme: Ekran 1 gösterimi, arka plan yazma, EPYS bekleme sınırları)

- **Ekran 1 gösterim hatası:** veri türü/dönem/çekim değişince eski satırlar tabloda kalıyordu ("Tüketim seçtim, Üretim görünüyor"). Seçim değişince tablo artık hemen boşalır; tablonun üstünde gösterilen verinin türü · dönemi · çekimi yazar. Kaynak seçimi iş parçacığı başlamadan GUI'de sabitlenir (Ekran 1, 4, birleşik ve hata ekranları; 2 zaten öyleydi). Geç gelen eski sonuç yine reddedilir.
- **Arka plan yazıcı:** Ekran 1 ve 2 çekimleri checkpoint'leri ayrı bir yazıcı thread'inde yazar (önce yerel Parquet, sonra ortak alana kopya). 10.12 thread dökümlerinde Ekran 1 detay aşamasının ~%75'i ortak alana yazmayı beklerken tüm istek thread'leri boştaydı.
- **Ortak alan ağ hatası:** WinError 59/64/53/121 gibi geçici ağ hatalarında Parquet/JSON yazımı (atomik, tekrarlanabilir) en fazla 4 kez yeniden denenir. 08.12'de bir Ekran 1 çekimi tek bir WinError 59 ile tamamen düşmüştü. Erişim reddi gibi kalıcı hatalar denenmez.
- **EPYS bekleme sınırları:** sunucunun "sonra dene" (Retry-After) süresi en fazla `retry_after_max_seconds` (varsayılan 60 sn; kütüphane 6 saate kadar bekleyebiliyordu). Okuma zaman aşımı `read_attempts` (varsayılan 2) kez denenir; 429/5xx için `max_attempts` geçerli. Hiç istek bitmediğinde ekranda "EPYS yanıtı bekleniyor; geçen süre" yazar (Ekran 1, 4).
- **Parquet yazıcı:** bir checkpoint'in ilk satırında olmayan (veya iç içe nesnesi boş gelen) alanlar o checkpoint'in tamamında düşüyordu (pyarrow `from_pylist` yalnız ilk satıra bakar). Artık tüm satırlardaki alanların birleşimi yazılır; dönüştürme ~%15-25 daha hızlı.
- `config.example.toml`: `hourly_max_workers` 15 → 10; `[http]` altına `retry_after_max_seconds`, `read_attempts`. Mevcut config'e eklemek zorunlu değil (varsayılanlar geçerli).
- **Tanı raporu v2:** EPYS hata mesajı tam (correlationId ayıklanır), saatlik çekimin bağlı olduğu Ekran 1 çekimi en yeni mi, kaynak/sn hızı, checkpoint'ler arası sütun farkı, örnek hatalı kaynak ID'leri.

## 0.1.43 — 2026-12-08 (Analiz: her tablo her tabloyla, eşleşme denetimi, ortak klasöre yayın)

- Analiz ekranında **Tablolar** ve **Birleştirme** sekmeleri: istediğiniz kadar tablo (her biri kendi kaynağı ve dönemleriyle; aynı kaynak farklı dönemlerle de olur). Tablolar sırayla birleştirilir: eşleşenler, soldakilerin tümü + eşleşen, iki tarafın tümü, yalnız eşleşmeyen (tutarsızlık tespiti) veya alt alta ekleme. Sütunlar tablo adıyla öneklenir (`Özet.meterId`).
- Anahtar eşitleme kuralları: olduğu gibi, sayı, metin (boşluk/büyük-küçük harf/İ-I duyarsız), saat/gün/ay (İstanbul). Gerçek şemadaki farklar için: `meterId` 1–2 ham/5/6'da sayı, 2 normalize'de metin; saat `+03:00` / `Z`. Birleştirme penceresi tiplere göre kural önerir.
- **Eşleşme denetimi** her çalıştırmada: iki tarafın satır sayıları, eşleşen/eşleşmeyen ve tekrar eden anahtarlar. Tekrar eden anahtar satırları çoğaltacaksa durur ve onay ister; onay analizin tanımına kaydedilir. "Eşleşme Raporu" son denetimi gösterir.
- Ölçüler metin olarak saklanan sayıları (5/6 numaralı ekranlar) otomatik çevirir.
- **Hazır…** tarifler: 1+2 Özet Üretim/Tüketim ⟷ Onaylı Sayaç (meterId, sayı kuralı) ve 4+5 Saatlik Tüketim ⟷ Onaylı Sayaç Saatlik (eic ⟷ meterEic metin + effectiveDate saat). Sıradan analiz olarak yüklenir, düzenlenip kaydedilebilir.
- **Ortak Klasöre Yayınla…**: sonuç (tablo filtreleri ve görünür sütunlarla) `yayin\<Konu>\<Ad>.csv|.parquet` olarak, analiz tanımını içeren `.json` ile yazılır. "Sabit adla güncelle" (Oracle DV aynı dosyayı yeniler) veya tarihli kopya. Ortak kök yoksa oluşturmaz; ad temizlenir, klasör dışına yazılamaz.
- v0.1.42'de kaydedilmiş analizler tek tablolu ("A") olarak açılır.
- Ölçek (yerel): 1,49 M ⟷ 1,46 M saatlik satır EIC + saat birleştirmesi: denetim 0,9 sn, birleştir + formül + sayaç×gün özeti 1,1 sn.
- Testler (Linux, Py 3.12): 556 geçti, 2 atlandı.

## 0.1.42 — 2026-12-08 (D2a: 7 Analiz ve Raporlama)

- Yeni ekran **7 Analiz ve Raporlama**: kaynak (1, 2, 4, 5, 6 numaralı ekranların verileri veya 1+2 birleşik) ve bir/birden çok dönem seçilir; formüllü sütunlar, formülle satır filtresi, gruplama + ölçüler (toplam, ortalama, min., maks., sayı, ayrık sayı, medyan, std. sapma, satır sayısı), sütunlara yayma (pivot) ve özet sonrası formüller tanımlanır.
- Formüller Türkçe Excel gibi yazılır (`EĞER([Üretim] > 0; [Kayıp] / [Üretim]; 0)`, ayraç `;`, ondalık `1,5`). 48 işlev: mantık, matematik, metin, İstanbul saatine göre tarih/saat (SAAT, GÜN, HAFTANINGÜNÜ…) ve aykırı değer için grup işlevleri (ZSKOR, GRUPORTALAMA, GRUPSTD, GRUPMEDYAN, ÖNCEKİ, SONRAKİ…). Yalnız izin verilen işlevler çevrilir; formülle dosya okunamaz/yazılamaz. Sıfıra bölme ve çevrilemeyen değer hata değil boş verir; metin karşılaştırması büyük/küçük harf (ve İ/I) duyarsızdır.
- **Çalıştır** sonucu bir kez hesaplayıp bilgisayarınızda yerel bir Parquet dosyasına yazar (ortak klasöre değil); tablo bu dosyayı sayfalar, sıralar, filtreler. Hesaplama iptal edilebilir; okuma kilidi yalnız hesap süresince tutulur.
- Dışa aktarma: Excel (mevcut), **CSV** ve **Parquet** (milyonlarca satır için). Sütunları Düzenle görünümü ve sonuç filtreleri dışa aktarıma uygulanır.
- Analizler kaydedilir: **kişisel** (yerel) veya **ortak klasörde paylaşılan** (yalnız sahibi değiştirir/siler). Yalnız tanım saklanır, veri saklanmaz.
- Ölçü eklerken sütun sözlüğündeki varsayılan özet işlemi önerilir; güç/fiyat/oran sütunlarında "Toplam" için uyarı gösterilir.
- 3. ekran birleştirmesi analiz kaynağıyla aynı ortak fonksiyonu kullanır (davranış değişmedi).
- `scripts/dump_lum_schemas.py`: her ekranın son çekiminin sütun adları/tipleri (veri değeri yazmaz; zaman sütunları için tek örnek biçim). 4+5 birleştirmesi için.
- Ölçek denemesi (yerel disk, 1,49 M saatlik satır, 40 dosya): sayaç bazında ZSKOR filtresi 1,0 sn, sayaç×gün özeti 0,5 sn, sayaç×saat pivotu 1,0 sn; hazır sonuçta sayfa ~30 ms.
- Testler (Linux, Py 3.12): 523 geçti, 2 atlandı.

## 0.1.41 — 2026-12-03 (D1: Sütunları Düzenle)

- Yol haritası (kullanıcı kararı): D1 → D2 → D3 öne alındı; E1 kapalı sayıldı (v0.1.26 EIC düzeltmesi kullanıcı tarafından doğrulandı); P4 iki bilgisayarlı kabul, EXE dağıtımından hemen önceye, en sona alındı.
- Tüm veri ekranlarında **Sütunları Düzenle**: sütunları gizle/göster, sırala (En Üste/Yukarı/Aşağı/En Alta), ara, Tümünü Göster, Varsayılana Dön. Düğme özelleştirilmiş görünümde "N/M sütun" gösterir.
- Görünüm ekran + veri türü bazında hatırlanır (ör. LÜM Özet / Üretim) ve adlandırılmış kişisel görünümler kaydedilip uygulanabilir. Görünümler yerel önbellekte (`column_views.json`) tutulur; ortak klasöre yazılmaz. Bozuk dosya görüntülemeyi engellemez.
- Tablo ve Excel dışa aktarımı görünür sütunları seçilen sırayla kullanır; filtreler ve sıralama gizli sütunlarda da çalışır, veriler değişmez. Excel'de isteğe bağlı **ham sütun adları** seçeneği.
- Şema değişirse kayıtlı görünümde olmayan yeni sütunlar görünür olarak eklenir (veri sessizce gizlenmez); hepsini gizleyen görünüm tüm sütunları gösterir.
- Düzeltme: `QueryEngine.select_sql(selected_columns=…)` sütun bilgisini kaynak sırasıyla döndürüyordu; sıralama değişince başlık ile veri yanlış eşleşirdi. Artık seçim sırasını izler.
- Testler (Linux, Py 3.12): 470 geçti, 2 atlandı.

## 0.1.40 — 2026-12-01 (P4: EXE + canlı klasör kabul kılavuzu)

- P4 kılavuzu (`docs/p4-iki-bilgisayar-kabul.md`) yeniden yazıldı: Python yalnız PC1'de; PC2 yalnız EXE ile normal işlemler yapar. Testler kullanıcı kararıyla canlı ortak klasörde, gerçek ama önemsiz çekimlerle (başarısız eski bir çekim, 3 gerçek takılı çekim) yapılır; kalıcı silme yalnız gereksiz bir çekimde.
- `scripts/p4_test_root.py`: `status` her kökte (salt okunur); yeni `snapshot` / `verify-run` (tek çekimi taşıma öncesi kaydeder, Çöp Kutusunda ve geri yükleme sonrası bayt bayt karşılaştırır); kilit tutucular canlı kökte yalnız açık `--live` bayrağıyla çalışır.
- Pencere başlığı sürümü gösterir (`LÜM Desktop v0.1.40`): iki bilgisayarın aynı sürümde olduğu EXE'den görülebilir.
- Güvence testi: dönem kilidi tutuluyken çekim, hiçbir giriş/HTTP isteği yapılmadan ve manifest oluşturulmadan reddedilir.
- Testler (Linux, Py 3.12): 449 geçti, 2 atlandı.

## 0.1.39 — 2026-12-01 (P4 hazırlığı: iki bilgisayarlı kabul aracı ve protokolü)

- `scripts/p4_test_root.py`: canlı kökten yalnız okuyarak küçük bir TEST kökü hazırlar (3 çekim + referans çekimi + 48 saatlik takılı çekim, SHA-256 baseline, `config.p4.toml`); `status`, `verify` (bayt bayt; Çöp Kutusundaki aynı baytlar korunmuş sayılır; `--expect-purged`), `hold-lease`, `hold-writer-lock` (uygulamanın gerçek kilit kodu). İşaret dosyası olmayan köklerde kilit/durum komutları çalışmaz; canlı kök yanlışlıkla kilitlenemez. `LUM_COMMON_ROOT_DIR` tanımlıysa durur.
- `docs/p4-iki-bilgisayar-kabul.md`: B1/B2/C kabul maddelerini EPYS gerektirmeyen 11 iki bilgisayarlı test (T1–T11) ve 2 EPYS'li tek bilgisayar testi (T12–T13) olarak, beklenen sonuçlar ve sonuç formuyla tanımlar.
- Düzeltme (v0.1.37–38 talimatı): B2 kabulü tamamlanana dek canlı kökte Çöp Kutusu işlemleri ve takılı çekim kapatma yapılmamalı; bunlar P4'te test kökünde denenir.
- Uygulama kodu değişmedi. Testler (Linux, Py 3.12): 446 geçti, 2 atlandı.

## 0.1.38 — 2026-12-01 (Takılı çekimleri kapatma: tek adım)

- "Takılı Çekimleri Bul" artık Run ID yazdırmaz: tek pencerede tüm takılı çekimler onay kutularıyla (varsayılan seçili) listelenir; "Seçilenleri Kapat" seçilenlerin hepsini tek işlemde kapatır. Kapatılamayan olursa çekim bazında nedeni gösterilir; sonuç mesajı liste yenilendikten sonra da görünür kalır.
- Güvenlik denetimleri değişmedi: her çekim, işlem anında ortak koruma kilidi ve yazıcı kilitleri altında yeniden kontrol edilir (24 saat hareketsizlik, kilit alınabilmesi, durum hâlâ running). Kalıcı silmedeki Run ID onayı korunur (geri alınamaz işlem).
- Teşhis: Çöp Kutusu "referans taraması" artık v0.1.37 yöntemini ölçer (klasör listelemesi sayısı, süre, listeleme başına süre); epoch okuma bulgusu güncel davranışı anlatır.
- 26.11→01.12 Windows ölçümü (v0.1.37): Çöp Kutusu envanter provası 470,2 sn → 28,1 sn; manifest taraması 4,9 sn → 0,5 sn.
- Testler (Linux, Py 3.12): 440 geçti, 2 atlandı.

## 0.1.37 — 2026-11-26 (P3: Çöp Kutusu performansı + takılı çekimler)

- Kanıt: 26.11 Windows salt okunur provası — 1 dosyalık çekimin taşıma denetimi 470 sn; sürenin tamamı diğer 9.401 dosya için kök klasöre kadar yapılan 151.516 sembolik bağlantı kontrolü.
- Sahiplik denetimi artık klasör listelemesiyle: ortak üst klasörler bir kez kontrol edilir, her çekim ağacı bir kez (8 paralel iş parçacığıyla) listelenir; bağlantı bilgisi listelemeden gelir. Manifestler tek listelemeyle bulunur ve paralel okunur. Yerel modelde 475 sn → 6,4 sn; çağrı sayısı 147.840 → 9.808. Taşıma ve kalıcı silme aynı yöntemi kullanır.
- Güvenlik garantisi korunur ve bir noktada sıkılaşır: başka bir çekimin ağacında manifestte geçmeyen bir yerde bile bağlantı varsa işlem reddedilir. Paylaşılan dosya tespiti, kilitler, jurnal adımları ve hata mesajları değişmedi; mevcut 51 Çöp Kutusu testi aynen geçer.
- Yeni: Çöp Kutusu ekranında "Takılı Çekimleri Bul". 24 saattir hiçbir dosyası değişmeyen ve hiçbir yazıcı kilidi tutulmayan `running` çekimleri listeler; seçilen çekim Run ID aynen yazılıp onaylanınca `failed` olarak kapatılır (`abandoned` kaydı: kim, ne zaman, neden). Kilitler gerçekten alınamıyorsa reddedilir. Veri dosyalarına dokunulmaz; kapatılan çekim normal denetimlerle Çöp Kutusuna taşınabilir.
- Teşhis: katalog taraması bulgusu güncel davranışı anlatır (arka planda, dondurmaz).
- Testler (Linux, Py 3.12): 438 geçti, 2 atlandı.

## 0.1.36 — 2026-11-26 (P2b: filtre değer araması)

- "Değerleri Listele" artık ana Qt thread'inde okuma kilidi almaz; kilit (ortak klasörde dosya işlemleri, Çöp Kutusu işlemi sürerken bekleyebilir) ve DISTINCT sorgusu işçide çalışır. Sütun tipi, filtre alanları yüklenirken okunan şemadan alınır.
- Her arama bir istek kimliği taşır; daha önce başlatılmış yavaş bir aramanın sonucu yeni aramanın listesinin üzerine yazamaz.
- Süren arama iptal edilebilir: İptal düğmesi, pencereyi kapatma, yeni arama veya veri kaynağı değişikliği DuckDB sorgusunu keser (`QueryCancel`, `QueryCancelledError`). İptal sessizdir, hata olarak gösterilmez. Pencere geçen süreyi saniye olarak gösterir.
- v0.1.35 takibi: katalog ısınması pencere oluşturulduktan sonra başlar (açılış 0,4 sn gerilemesi); aynı kök için eşzamanlı taramalar sıraya alınır, ikinci tarayıcı ilkinin okuduğu manifestleri yeniden kullanır (açılıştaki yinelenen 4,1 sn tarama).
- DISTINCT sonuçları, sıralaması ve 100 değer sınırı değişmedi. Okuma kilidi arama boyunca tutulmaya devam eder.
- Testler (Linux, Py 3.12): 423 geçti, 2 atlandı. Gerçek demo Parquet ile uçtan uca: istek GUI süresi 0,1 ms, kilit işçide, kilit dosyası bırakıldı.

## 0.1.35 — 2026-11-25 (Ekran geçişlerinde donma giderildi + bakım)

- Kanıt: 25.11 Windows ölçümü — manifest başına ~50 ms SMB okuması, 133 manifest için 2,6–3,1 sn tam tarama; 1/3/4/5 ve Hata Kayıtları ekranları bunu ana Qt thread'inde yapıyordu (en uzun 6,3 sn). Ayrıca katalog kilidi tarama boyunca tutulduğu için arka plan taraması ana thread'i 1,8 sn bekletiyordu.
- Artımlı katalog: değişmeyen (mtime+boyut) manifestler yeniden okunmaz; 5 dakikada bir tam doğrulama okuması yapılır. Tüm katalog kullanıcıları (ETL, Çöp Kutusu, E0) bundan yararlanır; davranışları değişmez.
- Arayüz kataloğu arka plan modunda: dönem/çekim listeleri bellekten gelir, tek bir arka plan thread'i yeniler, kilit disk okuması sırasında tutulmaz. Ekran geçişinde ortak klasöre erişilmez. Boş ekran liste gelince dolar; dolu ekran kullanıcının filtrelerini korur ve bir sonraki ziyarette seçim korunarak yenilenir. Sorgular işçide get()/files()/okuma kilidiyle yeniden doğrulanmaya devam eder.
- 1/3/4 ekranlarında yenilemede seçili çekim/görünüm korunur.
- E0 düzeltmesi: okuma kilidi, ortak kök/manifest klasörü yoksa hiçbir klasör oluşturmadan hata verir.
- B1'den beri eskimiş 3 test güncel davranışa uyarlandı (işçide devam doğrulaması, yalnız manuel devam, yalnız doğrulanmış batch tamamlanmış sayılır).
- Teşhis: `scripts/diagnose_lum_storage.py` (eski adıyla gelen diag kopyası kaldırıldı), kalıcı `.guard` dosyaları eski kilit sayılmaz, 24 saati aşan `running` çekimler raporlanır. `watch_lum_ui.py` v2.
- Testler (Linux, Py 3.12, PySide6 6.10.2): 414 geçti, 2 atlandı. Gecikme simülasyonunda (133 manifest × 50 ms) en uzun ekran geçişi 44 ms. Canlı SMB doğrulaması Windows'ta yapılmalıdır.


## 0.1.33 — 2026-11-11 (Onaylı sayaç CAS/TGT, bekleme görünürlüğü ve bellek sınırı)

- CAS form-urlencoded TGT isteği korundu; CAS için bağımsız 60 sn timeout ve `TGT-` biçim doğrulaması eklendi. Token hiçbir UI/log alanına yazılmıyor.
- Bilinen resmi QA/PROD CAS/EPYS sunucuları farklıysa daha ilk aşamada açık hata veriliyor. Onaylı sayaç çekimi, uzak özet Parquet taramasından önce TGT alıyor.
- Veri Yönetimi CAS/TGT testi, EPYS_PASSWORD ortam değişkeni desteği, ayrıntılı aşama/işlem süresi ve HTTP bekleme heartbeat uyarıları içeriyor.
- Büyük onaylı sayaç ham verisi artık tek pandas DataFrame üzerinde normalleştirilmiyor. DuckDB tek ağ taramasıyla yerel, geçici ve hash-bölümlü Parquet oluşturur; her bölüm ayrı işlenip atomik nesil yayınlanır.
- Boş geçici normalizasyon çıktısı hata kabul ediliyor; başarısız/kısmi manifest arayüzde yanlışlıkla başarı olarak gösterilmiyor. Devam edilecek Run ID manifest kontrolü Qt ekranından arka plan işçisine taşındı.
- Canlı EPYS/SMB bağlantısı ve tam Windows PySide6/DuckDB/PyArrow entegrasyonu bu konteynerde doğrulanamadı; `docs/approved-meter-cas-responsive-v0133.md` Windows kabul listesini içerir.

## 0.1.32 - 2026-11-09 (Package C: shared column terminology)

- Added a single versioned `metadata/column_dictionary.json` under the configured common root. Shared atomic writes are serialized with a cross-machine byte-range OS guard and a compare-and-swap revision check.
- Every edit, removal and undo appends an audit entry with actor, timestamp, physical field, before/after values and revision. Undo cannot overwrite a newer edit of the same field.
- Added a lazy `Sutun Sozlugu` desktop page to discover physical columns from saved manifest schemas (optional Parquet schema fallback), edit display name, canonical field, data type, semantic type, unit and aggregation, and review/undo changes.
- Explorer table headers, filter column captions and streamed Excel header cells use friendly names without changing SQL column names, physical Parquet files, raw filter identities or numeric cell values. Duplicate captions are disambiguated with the original field name.
- Explicit `period_month` and `meter_id` normalization helpers prepare for Package D; matching labels or canonical-field values NEVER trigger automatic joins.
- Tests verify write conflicts, corruption safety, recovery after failed atomic save, history and undo, semantic mapping, multi-run field discovery and real XLSX output. Qt tests are bundled for Windows; not executable in this container without PySide6/DuckDB/PyArrow.
- No EPYS calls or destructive operations were performed against a real shared data root.

## 0.1.31 - 2026-11-03 (B2: responsive trash preview and UI sections)

- Deletion preview and source-run listing now use Qt background workers; progress
  reports scanned file and manifest counts plus elapsed time without blocking UI.
- Shared-root trash move still rechecks all path ownership, references, and
  active leases under coordinated locks, but removes one redundant full scan.
- File enumeration uses os.scandir with explicit no-symlink/junction rules.
- Trash screen listing is asynchronous, with visible busy state; data pages
  refresh lazily on revisit after catalog changes, avoiding cascading blocking.
- Data Management uses three collapsible panels with independent deletion
  period/group selection; normal ETL stop/resume controls are preserved.
- No destructive action was run on a real shared LUM_DB. Windows Qt/SMB
  performance and interactive acceptance are required before live use.

## 0.1.30 — 2026-11-03 (Paket B2 — Çöp Kutusu / geri yükleme, test sürümü)

- Run ID, grup, dönem, symlink/junction, Parquet dosya sahipliği ve
  başka çekimlerle paylaşılan kaynaklar için silme ön kontrolü.
- Aynı ortak kökte geri alınabilir `.trash` arşivi; işlem günlüğü,
  tombstone, çoklu süreç okuma kilidi ve paylaşılan katalog epoch'u.
- Veri Yönetimi önizlemesi ve Çöp Kutusu ekranı eklendi; geri yükleme
  dosyaları/teknik Run ID'yi korur. Kalıcı silme ayrıca tam Run ID ve
  ikinci onay ister; işlem yetki/tamamlanma audit kaydı bırakır.
- Kurtarma sınır testleri: aktarım ortasında SMB kesintisi, dizin çakışması,
  başka çekimde referans, nested symlink, final purge rmdir/epoch kesintisi.
- Yalnız bağımsız geçici kökler test edildi; gerçek Windows/SMB, Qt ve
  DuckDB/PyArrow entegrasyon kabulü bekleniyor. Üretim kökünde Çöp Kutusu
  ve özellikle kalıcı silme kullanılmamalıdır.

## 0.1.29.post2 — 2026-11-03 (Paket B1 — saatlik devam test sıralaması)

- `test_hourly_stop_resume.py` artik DuckDB `SELECT DISTINCT` sonucunu `ORDER BY`
  olmadan sabit sirada kabul etmiyor. Ilk ve devam cekimlerinin **tum kaynak
  ID'leri tam bir kez** islemesini `Counter` ile dogruluyor.
- Iki ayri ve sirasi degistirilmis kaynak listesi icin PyArrow/DuckDB
  gerektirmeyen gercek RunStore/HourlyDetailPipeline regresyonu eklendi.
- Aktif kaynak Run ID sabitleme, durdurma ve devam etme algoritmasi degismedi;
  sadece testler, surum numarasi ve dokumantasyon guncellendi.
- Tam entegrasyon ve Windows/SMB kabul testleri ayri dogrulama gerektirir.

## 0.1.29.post1 — 2026-11-03 (Paket B1 — Windows pytest düzeltmesi)

- `test_monthly_stop_resume.py` ve `test_hourly_stop_resume.py` içindeki sahte
  yapılandırmalara kuralları karşılayan ama ağ isteği gerektirmeyen
  `auth.cas_url=https://cas.example.invalid` eklendi. Üretim `require_urls`
  doğrulaması değiştirilmedi.
- `test_meter_normalization_resume.py` içindeki doğrudan Parquet yazımına,
  gerçek normalizasyon pipeline'ının kullandığı `_lum_*` metadata alanları
  eklendi. `write_parquet_atomic` sözleşmesi değiştirilmedi.
- Düzeltme sadece test fikstürleri, sürüm numarası ve dokümantasyondadır;
  B1 çalışan çekim/durdurma/devam algoritmalarına dokunulmadı.
- Windows için gerçek PyArrow, DuckDB ve PySide6 entegrasyon testleri halen
  kullanıcı ortamında yeniden çalıştırılmalıdır.


## 0.1.29 — 2026-11-02 (Paket B1 — Durdurma / Devam)

- Onaylı sayaç/aylık/saatlik veri çekimlerine işbirlikçi durdurma ve aynı Run ID ile güvenli devam eklendi.
- Dosya kilitlerine OS düzeyinde koruma ve doğrulanmış sahiplik; yalnız yaşa bakıp kilidi devralma kaldırıldı.
- Veri Yönetimi'nde Durdur ve manuel devam listesi; eski kaynak/dönem/yenileme parametreleri reddedilir.
- Eksik batch dosyaları tamamlanmış sayılmaz; durdurulan sonuçlar eksik durum etiketiyle gösterilir.
- Normalize sayaç Parquet'inde tek aktif jenerasyon; manifest dosya listesi (string) ile batch listesi (dict) arasında ortak kaynak parmak izi kuralı.
- Windows/SMB güvenlik ve rollback adımları: `docs/package-b1-stop-resume-windows.md`. B2 Çöp Kutusu **bu sürümde yoktur**.

## 0.1.28 — 2026-10-27 (Paket A — filtre/takvim/açılış)

- Dönem seçicisi tüm yüzeyi tıklanabilir takvim ve Türkçe ay adı.
- Türkçe görünen tarihlerin parametreli SQL ile filtrelenmesi; ISO arama korunur.
- On-demand, aratılabilir, en çok 100 benzersiz değer önerisi; orijinal değerle filtreleme.
- Lazy screen initialization; GUI için kısa ömürlü manifest snapshot (10 sn) ve işlem sonrası invalidasyon.
- Veri çekimi/normalizasyon kodu ve ham veriler değişmedi.

## 0.1.27 — 2026-10-27 (Paket A)

- Merkezi `temporal.py` ile saatli/saat olmadan tarih formatları ve İstanbul saat dilimi (yalnız timezone-aware girdilerde) eklendi.
- `RunInfo.label` kullanıcıya dönük `gg.aa.yyyy - ss.dd` oldu. Çakışan dakika etiketlerine ayırt edici ek; seçili teknik Run ID `currentData`, tooltip ve sağ tık kopyalama ile korunur.
- Veri Yönetimi `QDateEdit` / Türkçe takvim; `YYYY-MM` servis dönemi ve eski `normalize_period` sözleşmesi korunur.
- Tablo `Qt.DisplayRole` kullanıcı formatını, `Qt.ToolTipRole` ve `Qt.UserRole` özgün değerleri gösterir. Filtreleme/sıralama SQL'ine dokunulmadı.
- Excel gerçek tarih hücreleri `dd.mm.yyyy` ve `dd.mm.yyyy" - "hh.mm` ile yazılır, timezone Excel'e taşınmaz; streaming ve atomik dosya değiştirme sürer.
- Testler ve Windows doğrulama talimatları: `docs/package-a-turkish-ui.md`. Canlı API çağrısı yoktur.


## 0.1.26.post1 — 2026-10-27

- `test_summary_meter_eic_fallback.py` içindeki SQLite alt sorgusunda garanti
  edilmeyen `ORDER BY ROWID` kullanımı kaldırıldı. Beklenen sonuçlar
  `Counter` ile, tekrar eden `NULL` değerleri korunarak doğrulanır.
- Yalnızca test düzeltmesi yapıldı; üretim kodu, EIC dönüşümü ve servis
  isteklerinin davranışı değiştirilmedi.

## 0.1.26 — 2026-10-26

- Üçüncü ekrandaki **üretim karşılaştırması** için `summary__meterId` alanı
  boş veya kaynak Parquet şemasında yoksa, 40Z EIC sütunlarından türetilir.
  `uniqueId`, `eic`, `etsoCode`, `uniqueId/eic` ve ayarlanmış sütun adı
  desteklenir. 40Z olmayan/geçersiz kodlar reddedilir; mevcut dolu meterId
  değiştirilmez. Eski summary run'ları yeniden indirilmeden ekranda
  eşleşebilir; hiçbir ham Parquet yeniden yazılmaz.
- E0 CLI aynı sanal dönüşümü kullanır: yeni teşhis ekranla aynı kurala göre
  eşleşme sayısını hesaplar. v0.1.25 ile üretilen E0 baz sayıları bundan
  dolayı değişebilir.
- Onaylı sayaç servisinde `isLastVersion=True` ile **başarılı ama boş**
  dönen sayaçlar, mevcut tekli sorgu adımından sonra bir kez daha
  `isLastVersion: null` ile denenir. Yanıtta birden fazla sürüm gelirse
  tarih/saat ve saat dilimine göre en yeni `version` seçilir; aynı sürümün
  birden çok satırı varsa tamamı korunur. Geçersiz/karışık sürümler yanlış
  seçilmek yerine hata kaydı oluşturur.
- Sorgu zamanındaki iyileşme sadece **yeni onaylı sayaç run'larında** geçerlidir;
  geçmişte `empty` olarak tamamlanmış ID'ler eski manifestlerde yeniden
  işlenmez. Yeni dönem çekimi (Tam yenileme) gereklidir.
- Saf SQL ve API payload regresyon testleri, eksik sürüm ve kronolojik
  sıralama senaryoları ile Windows üzerinde çalıştırılabilecek tam Parquet
  entegrasyon testleri eklendi. Canlı EPYS sorgusu yapılmadı.


## 0.1.25 — 2026-10-12

- 2. ekranın ilk açılışta ham onaylı sayaç kayıtlarını göstermesi düzeltildi;
  aynı run için 3. ekranın kullandığı `approved_meter_normalized` varsa
  2. ekranın varsayılan görünümü de aynı veri setidir.
- Görünüm değiştirildiğinde sorgu, filtre ve Excel dışa aktarımı seçilen
  normalize veya ham veri setini kullanır. Elle seçilmiş ham görünüm korunur.
- `Tüm çekimler` seçeneğinde farklı run'lar arası tekrar toplama riski uyarısı
  gösterilir; hiçbir ham veya normalize Parquet yeniden yazılmaz.
- E0 CLI artık rapor klasörünün yanı sıra dosyaların tam yollarını yazdırır.
  Mevcut `--output-dir` ile yerel, kolay erişilebilir klasör seçilebilir.
- Yeni regresyon testleri: 2. ekran görünüm seçim politikası, kullanıcıdan
  gelen Ağustos dönem parça/tam örneği ve rapor konumu bildirimi.

## 0.1.24 — 2026-10-12

- Onaylı sayaç 10'lu batch hata/boş döner veya bazı ID'leri atlar ise
  eksik/hatalı sayaçlar tek tek (`meterIds: [id]`) sorgulanır.
- Başarıyla alınmış ID'ler korunur; kalıcı hatalar tekil ID olarak saklanır.
  Yeni run'larda sayaç bazlı tamamlanma işaretleri resume tekrarını azaltır.
- Normalizasyonun sayaç+version kırılımı sayaç+etkin dönem kırılımına
  düzeltildi; farklı version'lar aynı dönemde çift sayılmaz.
- Geçerli tam dönem satırı parça toplamına önceliklidir. Tam satır yoksa
  örtüşen parçalar toplanmaz ve incelenmesi gereken durum olarak kaydedilir.
- Mevcut E0 teşhis aracı/üçüncü ekranın birleştirme kuralı değiştirilmedi.
- Geçmiş run dosyaları ve normalize edilmiş eski datasetler otomatik
  onarılmıyor: yeni Tam yenileme run'ı açılması gerekir.


## 0.1.23.post1 (E0 Windows düzeltmesi) — 2026-10-12

- Windows kurumsal hesaplarda symlink oluşturma izni yoksa (`WinError 1314`),
  yalnız symlink gerektiren iki kaynak güvenliği testi atlanır; testlerin
  diğer güvenlik kontrolleri korunur. Diğer I/O hataları gizlenmez.
- Teşhis CLI dönem uyuşmazlığında manifestin gerçek dönemini içeren
  `--period YYYY-AA` kullanım önerisini gösterir. Dönem koruması kaldırılmadı.
- Veri çekme, 3. ekran birleştirme mantığı ve kaynak Parquet değiştirilmedi.

## 0.1.23 (E0) — 2026-10-12

- Üçüncü ekran eşleştirmesine dokunmadan salt okunur teşhis CLI eklendi:
  `scripts/diagnose_merge.py`.
- Seçili LÜM özet ve onaylı sayaç run çiftinde mevcut ID+dönem eşitliğinin
  eşleşen/eşleşmeyen satırları, çoklu versiyon/fan-out ve aday nedenleri sayılır.
- Yerel atomik rapor: `summary.json`, maskeli `examples.csv`, tüm
  eşleşmeyen özet satırlarını içeren `unmatched_details.parquet`.
- CAS/EPYS sorgusu, veri seti yenileme, kaynak Parquet/manifest yazma yoktur.
- Paket A–D kullanıcı arayüzü geliştirmeleri ve E1 hata düzeltmesi henüz
  uygulanmadı; Windows gerçek veri doğrulaması gereklidir.

## 0.1.22 (A1) — 2026-10-09

- 4. ekran saatlik üretim/tüketim teşhisine `--dataset` ve `--worker-levels` eklendi.
- Aynı aylık özet `run_id` ve örnek ID kümesiyle sıralı turlar; hata olursa sonraki tur durur.
- Varsayılanda kapalı güvenli HTTP istek telemetrisi ve tur bazlı atomik JSON raporu eklendi.
- Parquet, ETL checkpoint, veri depolama, canlı servis URL'leri ve TLS/timeout ayarları değiştirilmedi.
- A2 kilit ve A3 devam düzenlemeleri bu pakete dahil değildir.


## 0.1.21 — 2026-10-08

- 4 numaralı üretim/tüketim çekimindeki hız farkını yerelde karşılaştırmak için
  sınırlı örnekli, önce önizleme gösteren tanı scripti eklendi.
- Script aynı saatlik POST ve sayfalamayı kullanır; ID, süre, satır, sayfa
  sayısı ve hata türünü ölçer. ETL verisi yazmaz; `--execute` olmadan canlı
  servis sorgusu yapmaz. Canlı performans testi kullanıcı ortamına bırakıldı.

## 0.1.20 — 2026-10-06

- 4 numaralı üretim ve tüketim işlemleri ile sonuç ekranları ayrıldı; birleşik
  çekim seçeneği kaldırıldı. 5. ve 6. başlıklar güncellendi.
- 5/6 çekimleri için ayrı yazma kuyruğu sınırı (varsayılan 1) ve HTTP future
  çarpanı (varsayılan 3) eklendi. Kuyruk kapasite dolmadan bloke edilerek
  bellekte bekleyen büyük batch sayısı azaltıldı.
- Yerel Parquet, ortak alana kopya, manifest ve yazıcı bekleme süreleri
  ilerleme günlüğünde raporlanır. Canlı serviste hız ölçümü yapılmadı.
- Batch manifesti uygulanırken önceki bütün sonuçlar tekrar sayılmaz;
  güncel hata sayısı yeni batch'e göre artımlı tutulur.

## 0.1.19 — 2026-10-02

- Onaylı sayaç yanıtındaki `effectiveDate` saatlik POST isteğinde `period`
  alanına aktarılır. `version` ve `meterId` aynı satırdan alınır; okuma tipi
  yönlendirmesi korunur.
- 0.1.18'in onaylı sayaç yanıtında yanlışlıkla `period` arayan doğrulaması
  `effectiveDate` olarak düzeltildi. Kaydedilmiş onaylı sayaç verisinde
  `effectiveDate` varsa yeniden çekilmesi gerekmez.
- Yerel teşhis aracı `check_approved_meter_effective_date.py` olarak güncellendi.

## 0.1.18 — 2026-10-02

- Saatlik sayaç isteği `period` alanını yalnız ham onaylı sayaç yanıtından
  alır. Önceki 0.1.17 sürümündeki `_lum_request_period` / `_lum_period`
  otomatik doldurması geri alındı.
- Yeni onaylı sayaç çekiminde yanıttaki `period` eksik veya boş ise ilgili
  istek grubu hata kaydı olur; Parquet'e sessizce eksik kayıt yazılmaz.
- `scripts/check_approved_meter_period.py` mevcut Parquet dosyalarındaki
  `period` sütunu ve boş değer sayısını internete bağlanmadan raporlar.

## 0.1.17 — 2026-10-02

- Ham onaylı sayaç yanıtında `period` bulunmadığında kaynak dönemi
  `_lum_request_period`, eski çekimlerde ise onaylı sayaç çekiminin
  `_lum_period` bilgisinden alınır. `version` ve `meterId` yine her
  ham satırdan alınır. Eski onaylı sayaç çekimlerinin yeniden alınması gerekmez.
- Yeni onaylı sayaç çekimlerine istek dönemi ayrıca kaydedilir; farklı
  çekim dönemine ait metadata görülürse yanlış istek yerine hata verilir.

## 0.1.16 — 2026-10-02

- Ham onaylı sayaç `readingType.key` değeri `SINGLE_PHASE` veya
  `THREE_PHASE` ise aynı `period/version/meterId` POST payload'ı ayrı
  `approved_meter_phase_hourly_url` servisine gönderilir.
- Diğer okuma tipleri mevcut `approved_meter_hourly_url` servisine gider.
  5. ve 6. ekranlar ayrı katalog gruplarında tutulur; eski karma çekimler
  korunur fakat yeni ekranlara karıştırılmaz.
- Okuma tipi yoksa sonraki satırların tipinin Parquet'te kaybolmaması için
  ham onaylı sayaçlarda `Okuma Tipi` kolonu her satırda oluşturulur.
- Aynı kaynak üçlüsünde çelişen okuma tipleri varsa yanlış URL'ye istek
  göndermek yerine açıklayıcı hata üretilir.

## 0.1.15 — 2026-09-29

- Onaylı sayaç saatlik isteğinin `period`, `version`, `meterId` değerleri
  aynı ham onaylı sayaç satırından alınır; kayıtta `period` yoksa artık
  seçilen çekim ayı ile otomatik doldurulmaz, işlem açıklayıcı hatayla durur.
- Saatlik istek hataları gönderilen üçlüyü ve kaynak run_id'yi gösterir.
- `scripts/check_meter_hourly_sources.py` seçilen sayaçların üçlülerini
  yalnız yerel kayıtlardan listeler; EPYS isteği yapmaz.

## 0.1.14 — 2026-09-29

- HTTP 400/500 yanıtlarında varsa EPYS `errors`, `message` ve `correlationId`
  bilgileri Hata Kayıtları ekranındaki hata metnine eklenir.
- 5. ekranın POST isteği korunur. Eski GET sürümündeki başarısız kaynaklar
  "Eksik/hatalı ID'leri tamamla" ile yeniden denenebilir.

## 0.1.13 — 2026-09-25

- Saatlik onaylı sayaç çekimi ve teşhis scripti doğrulanan POST yöntemine geçirildi.
- Üçlü anahtar ve sayfalama korunarak 31 yerel test geçti.

## 0.1.12

- items alanı eksik yanıtın boş veri sayılması düzeltildi.
- Saatlik loglara verili/boş/hatalı sayaçları eklendi.
- En fazla üç GET yapan teşhis scripti eklendi.
- Kaynak üçlü aktarımı ve şema hatası test edildi: 31 passed.

## 0.1.11 — 2026-09-24

- Onaylı sayaç full seçiminde koşulsuz resume hatası düzeltildi.
- Full/missing arayüz seçimi ve pipeline parametresi için regresyon testleri eklendi.
- 29 test geçti.

## 0.1.9 — 2026-09-22

- Saatlik Parquet sıkıştırması ve şema okuması yerel diske alındı.
- Kapalı dosya 4 MiB bloklarla geçici ortak dosyaya kopyalanıp yayımlanıyor.
- Başarısız aktarımda yerel dosya korunuyor; otomatik yeniden aktarım yok.
- Kuyruk sayacı yalnız bitmemiş işleri sayıyor; son aktarım aşaması gösteriliyor.
- Yerel testler: 24 passed.

## 0.1.8 — 2026-09-22

- Saatlik HTTP istekleri ile ortak alana Parquet/checkpoint yazımı birbirinden
  ayrıldı. Tek ve sıralı arka plan yazıcısı çalışırken istek sonuçları işlenmeye
  devam ediyor; `hourly_write_queue_size` RAM kullanımını sınırlandırıyor.
- Saatlik ilerleme mesajına toplam satır, ortalama ID/sn ve bekleyen yazma
  kuyruğu bilgileri eklendi. Böylece darboğazın servis mi disk mi olduğu izlenebiliyor.
- Tamamlanan kaynak ID'leri çalışma sonunda kompakt `_completed_sources.json`
  indeksine yazılıyor. Sonraki “yalnız eksikleri çek” çalışması yüzlerce batch
  manifestini ortak ağdan yeniden okumuyor; eski çekimler için fallback korunuyor.
- v0.1.7 onaylı sayaç normalizasyonu ve yarım çekime devam düzeltmeleri korundu.
- Otomatik test sonucu: `22 passed`.

## 0.1.7 — 2026-09-21

- Onaylı sayaç normalizasyonunda ham Parquet dosyalarının her partition için
  yeniden taranması kaldırıldı. Veri ortak alandan bir kez okunup aynı DuckDB
  hash kuralıyla bellekte partition'lara ayrılıyor.
- 8.424/8.424 gibi servis isteği tamamlanma noktasından sonra arayüz artık
  “normalizasyon hazırlanıyor” ve partition ilerlemesini açıkça gösteriyor.
- Aynı dönemde yarım kalmış onaylı sayaç çalışması varsa GUI aynı `run_id` ile
  otomatik devam ediyor; tamamlanmış request'ler yeniden gönderilmiyor.
- Normalizasyonun tek seferlik ham veri okuması hata verirse ayrıntı Hata
  Kayıtları ekranına yazılıyor ve süreç sonsuza kadar çalışıyor görünmüyor.
- Otomatik test sonucu: `22 passed`.

## 0.1.6 — 2026-09-21

- Onaylı sayaç ekranı, seçilen çekimde gerçekten bulunan ham/normalize
  görünümleri otomatik listeliyor ve satır sayılarını seçim alanında gösteriyor.
- Parquet veya şema açılamadığında genel mesaj yerine gerçek yerel hata ekranın
  altında ve tooltip içinde gösteriliyor.
- Onaylı sayaç çekimine bağımsız `approved_meter_max_workers` ve
  `approved_meter_pending_factor` ayarları eklendi; varsayılan worker sayısı 15.
- Veri Yönetimi logunda başlatılan işin worker sayısı gösteriliyor.
- Aynı bilgisayarda uygulama zorla kapandığında kalan kilit, PID artık yaşamıyorsa
  12 saat beklemeden güvenli biçimde kurtarılıyor. Gerçek çalışan süreç korunuyor.
- Otomatik test sonucu: `22 passed`.

## 0.1.5 — 2026-09-21

- LÜM özet, onaylı sayaç ve saatlik detay çalışmalarının hata kayıtlarını dönem
  ve çekim bazında gösteren, filtreleyen ve Excel'e aktaran Hata Kayıtları ekranı eklendi.
- Saatlik detay çekimine bağımsız `hourly_max_workers` ayarı eklendi; varsayılan
  değer 15 oldu.
- HTTP istekleri ortak diske checkpoint yazılırken daha uzun süre ilerleyebilsin
  diye sınırlı bekleyen iş kuyruğu genişletildi.
- Saatlik checkpoint sıklığı 100 ID'den 250 ID'ye çıkarılarak ortak ağdaki küçük
  dosya ve metadata yazma sayısı azaltıldı.
- Windows/Python 3.14 için adım adım EXE oluşturma ve ekip dağıtım rehberi eklendi.
- Build scripti sürümlü Windows ZIP dağıtım paketini otomatik oluşturuyor.
- Otomatik test sonucu: `20 passed`.

## 0.1.4 — 2026-09-17

- Sonuç gösterildikten sonra devam eden yükleme göstergesi düzeltildi; başarı ve
  hata yolları arayüz kilidini doğrudan kaldırıyor.
- Çok kolonlu tablolarda arayüzü uzun süre kilitleyen otomatik kolon genişliği
  hesabı kaldırıldı; sabit başlangıç genişliği ve elle boyutlandırma kullanılıyor.
- Ekranlara 100, 250, 500 ve 1000 seçenekli satır limiti eklendi.
- Arka plan işçilerinin yaşam döngüsü açıkça korunarak Windows/PySide sinyal
  gecikmelerine karşı dayanıklılık artırıldı.
- DuckDB sorgu thread sayısı `desktop.query_threads` ayarıyla kontrol ediliyor.
- Otomatik test sonucu: `17 passed`.

## 0.1.3 — 2026-09-17

- Filtre kolonları ilk veri sorgusundan önce arka planda yükleniyor.
- Parquet şemaları manifestte ve kullanıcıya özel yerel önbellekte tutuluyor.
- Normal sayfalama pahalı tam satır sayımını çalıştırmıyor; kesin toplam isteğe
  bağlı hale getirildi.
- İlk LÜM ekranında varsayılan görünüm üretim oldu; dört veri setinin birleşimi
  açıkça daha yavaş olarak etiketlendi.
- Checkpoint manifest güncellemesindeki tekrarlı tam tarama kaldırıldı.
- Varsayılan checkpoint boyutları daha az ve daha büyük Parquet dosyası
  oluşturacak şekilde yükseltildi.
- Otomatik test sonucu: `15 passed`.

## 0.1.2 — 2026-09-17

- Python 3.14 proje metadata'sında desteklenen sürümlere eklendi.
- Python 3.14 için pandas 2.3.3+, NumPy 2.4+ ve PyArrow 24+ seçimi tanımlandı.
- PySide6, DuckDB, PyInstaller ve geliştirme bağımlılıkları 3.14 uyumlu
  aralıklara güncellendi.
- Kurulum ve test komutları `py -3.14` kullanacak şekilde yenilendi.
- Python uyumluluk metadata'sı için otomatik test eklendi.

## 0.1.1 — 2026-09-17

- Windows `MAX_PATH` sınırına takılan Parquet geçici dosya adları kısaltıldı.
- JSON ve Excel atomik yazımlarında da aynı kısa geçici dosya yaklaşımı uygulandı.
- Yeni çekimlerin `run_id` değeri, klasör yolunu gereksiz uzatmayacak biçimde kısaltıldı.
- Windows uzun-yol senaryosu için regresyon testi eklendi.
- Bağımlılık aralıkları Python 3.12–3.13 hedefi için sabitlendi.
- Test sonucu: `11 passed`.
