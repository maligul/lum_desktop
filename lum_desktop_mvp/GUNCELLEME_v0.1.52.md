# LÜM Desktop v0.1.52: Güç sınırı kontrolü (K9), gerçek veri düzeltmeleri, yeniden skorlama

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın (yeni paket yok)
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0152.txt
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe scripts\diagnose_risk.py --config config.toml --run --mirror
```

**Config:** değişiklik zorunlu değil.
- Yeni K9 ayarları ve `K9 = 2` ağırlığı `config.example.toml` dosyasında açıklamalı olarak duruyor.
- `config.toml` dosyanızda `[risk.weights]` bölümü varsa `K9 = 2` satırını ekleyin. Eklemezseniz varsayılan 2 kullanılır.

## 2. Gerçek veri çıktısından gelen düzeltmeler

- **Usulsüzlük kayıtları artık yerele alınıyor.** Ekran 1 · Usulsüzlük verisi yerel önbelleğe kopyalanmıyordu ve her seferinde paylaşımdan okunuyordu. Bu yüzden "Usulsüzlük kaydı" adımı 572 sn, aylık kapsama bölümü de ay başına yaklaşık 24 sn sürdü. İlk çalıştırmada bir kez kopyalanır; sonrakiler yerelden okunur.
- **K6'nın atladığı satırlar artık ayrıntılı.** K6 11.896 satırı "eksik_değişken" diye atlamıştı ve üretim *arazi* için hiç model çıkmamıştı. Tanı artık "eksik_ayrıntı" satırında hangi sınıfta hangi değişkenin kaç satırda boş olduğunu yazıyor, örneğin `Üretim · arazi=2357 (mom_ratio 2300, cv 57)`. Bir sonraki çıktıda arazi sorununun nedenini göreceğiz ve gerekirse düzelteceğiz.

## 3. Güç sınırı (K9)

Kural: bir tesis kurulu gücünden fazla üretemez, sözleşme gücünden fazla tüketemez. LÜM verisi (Ekran 4 / Ekran 1) onaylı sayaçtan (Ekran 5) gelir ve EPYS'te güçte **kırpılır**. Ham değer yalnız Ekran 5'te vardır.

Her sayaç-ay için iki yeni sayı hesaplanıyor. Bir saatte P kW güç en fazla P kWh eder.

- **Güç üstü saat:** değerin gücü %2'den fazla aştığı saatler (`power_over_tolerance`). Bu saatlerde gücü aşan toplam kWh da tutulur.
- **Tavan saati:** değerin tam güçte olduğu saatler (±%0,5, `power_cap_tolerance`). Bu, LÜM kırpmasının izidir: ham değer daha yüksekti.

K9 bulgusu üretir:
- en az 3 güç üstü saat (`k9_over_hours`), **veya**
- en az 10 tavan saati (`k9_cap_hours`).

Skor eşikte 0,5, eşiğin 10 katında 1,0. Örnek nedenler:
- "Kurulu gücün (10 kW) üstünde 4 saat, fazla 12 kWh, en yüksek saat gücün 1,40 katı"
- "12 saat tam kurulu güçte (tavan): LÜM'de kırpılmış olabilir, onaylı sayaçla (Ekran 5) karşılaştırın"

Tüketimde "sözleşme gücü" yazar.

**Bulgu kaynağa göre okunur:**
- **Kaynak = Onaylı sayaç (Ekran 5):**
  - Güç üstü saat doğrudan kanıttır. Tesis beyan edilen gücün üstünde üretmiş ya da tüketmiş.
  - Gücü aşan kWh, LÜM'de kırpılan enerjiye eşittir.
- **Kaynak = LÜM (Ekran 4):**
  - Güç üstü saat beklenmez, çünkü kırpılmış olmalıydı. Görülürse ya kırpma yapılmamıştır ya da Ekran 1'deki güç kırpmada kullanılan güçten farklıdır.
  - Tavan saati, kırpılmış (aslında daha yüksek) üretimi gösterir. Bu tesisi Ekran 5 ile ayrıca çalıştırın.

K9 yalnız gücü bilinen sayaçların skoruna girer.

Tanıda üretim ve tüketim için birer satır var: "Güç sınırı (üretim, gücü bilinen …): güç üstü saati olan … · tavan saati olan …".

## 4. Kapasite faktörü (kW başına) skorlarda nerede kullanılıyor?

Kullanılıyor. Kontrollerin çoğu ham kWh yerine gücü hesaba katan oranlara bakıyor:

| Kontrol | Neye bakıyor |
|---|---|
| K2 Akran sapması | Üretimde **kapasite faktörü** (toplam ÷ (kW × saat)), tüketimde **kW başına ortalama**. Akran grubu: kurum × kaynak × sınıf × şehir. |
| K4 Grup içi sapma | VKN+Grup içinde **kW başına ortalama** |
| K6 Isolation Forest | kapasite faktörü, kW başına ortalama, tepe/güç, gece payı, sıfır saat, değişkenlik, önceki aya oran |
| K9 Güç sınırı | her saati gücün kendisiyle |
| K5 Usulsüzlük benzerliği | ortalama ve tepe değerin önceki aylara **oranı**. Güç sabitken bu, kapasite faktörü oranıyla aynıdır. |
| K1 / K3 / K8 | gece payı, aydan aya oran, sıfır saat oranı. Bunlar zaten ölçekten bağımsız. |

Not: LÜM güçte kırpıldığı için LÜM'deki kapasite faktörü kırpılmış üretime göredir. Kırpmanın etkisini K9'un tavan saatleri ve Ekran 5 kaynağıyla yapılan çalıştırma gösterir.

v0.1.53'teki güneş baz profili de kW başına saatlik üretimle kurulacak.

## 5. Mayıs–Kasım verisiyle modeller çalışır mı?

Evet. Saatlik veri 2026-05'te başlıyor ve her ay ekleniyor. Bunun sonuçları:

- **K1, K2, K4, K6, K8, K9:** her ay kendi içinde çalışır, geçmişe ihtiyaçları yok.
- **K3 aydan aya oran:** Haziran'dan itibaren çalışır. Geçen yılın aynı ayıyla karşılaştırma 2027-05'ten itibaren devreye girer. Şimdilik "geçen yıl" satırı kendiliğinden atlanır; hata vermez.
- **K5 en az 3 önceki ay ister.**
  - Mayıs usulsüzlüklerinin öncesi yok; bunlar "öncesi_yok" diye sayılır. Haziran ve Temmuz kısmen öncesine sahip.
  - Ağustos'tan itibaren tam çalışır.
  - Birden fazla ayı birlikte seçerseniz (örneğin 2026-08…11) daha çok usulsüz örnekle öğrenir.
  - Mevsim etkisi sorun değil: değişimler tüm sayaçların ortak değişimine göre ölçülüyor. Kasım'da her güneş santralinin üretiminin düşmesi tek başına "benzer değişim" sayılmaz.
- **K6 önceki aya oran:** Haziran'dan itibaren dolu.

Çalışmayı engelleyen bir durum yok. Tek maliyet süre: K5'in geçmiş ayları ilk seferde kopyalanıp hesaplanıyor (tanıda ay başına 4–8 dk). Sonraki çalıştırmalarda kopyalar yerelde hazırdır.

## 6. Ağırlıklar nasıl kullanılır?

**Skorun hesabı:**
- Her kontrol bir tesise 0–1 arası bir skor verir. Eşikte 0,5, eşiğin 10 katı ve üstünde 1,0. Birden çok ay seçildiyse en yüksek ay alınır.
- Tesisin risk skoru = 100 × Σ(ağırlık × skor) ÷ Σ(ağırlık). Toplamlar **o tesise uygulanabilen** kontroller üzerinden alınır:
  - K1 yalnız güneş üretimine,
  - K9 yalnız gücü bilinen sayaçlara,
  - K5 ve K6 yalnız çalıştıkları türe uygulanır.
- Bulgu çıkmayan bir kontrol 0 sayılır ama paydada kalır.

**Örnek:** bir güneş santralinde K1 = 1,0 (ağırlık 3) ve K2 = 0,5 (ağırlık 2) çıksın. Diğer uygulanabilir kontroller K3, K4, K5, K6, K8 ve K9; ağırlıkları 2, 2, 3, 2, 1, 2 ve hepsi 0.
- Pay: 3×1,0 + 2×0,5 = 4
- Payda: 3+2+2+2+3+2+1+2 = 17
- Risk = 100 × 4 ÷ 17 ≈ **24**

**Seviyeler** (`levels = [30, 60, 80]`): 0–30 Düşük, 31–60 Orta, 61–80 Yüksek, 81–100 Çok Yüksek.

**Nasıl ayarlanır:**
1. **Ağırlık 0** o kontrolü skordan çıkarır. Bulguları yine Bulgular sekmesinde görünür.
2. **Ağırlık, o kontrole ne kadar güvendiğinizi gösterir.** Doğrudan kanıta yakın kontroller daha yüksek tutulur: K1 gece güneş, K9 güç sınırı, K5 usulsüzlük benzerliği. İstatistiksel sapmalar (K2, K4, K6, K8) daha düşük tutulur; bunlar doğal çeşitlilikten de çıkabilir.
3. **Kalibrasyon için Usulsüzlük karşılaştırması sayfasını kullanın.**
   - Ağırlıkları değiştirin ve **"Ağırlıklarla yeniden skorla"** düğmesine basın. Veri yeniden okunmaz, saniyeler sürer.
   - Sonra "İlk %5 / %10 içinde yakalama" oranlarına ve "usulsüzlerin / diğerlerinin ortalama riski" farkına bakın.
   - Usulsüzleri listenin üstüne taşıyan ağırlıklar, ekibinizin incelediği türden vakalar için daha iyi ayardır.
   - Bir kontrolün ağırlığını artırınca yakalama düşüyorsa, o kontrol usulsüzlükten çok başka bir şeyi (veri kalitesi gibi) yakalıyor demektir. Onu ayrı bir liste olarak okuyun.
4. **Eşikler ağırlıktan farklıdır.** Eşikler (Ayarlar… düğmesi) bulgunun **çıkıp çıkmayacağını** belirler; değiştirmek için yeniden çalıştırmak gerekir. Ağırlık ve seviyeler yeniden skorlamayla değişir.

## 7. Sırada (v0.1.53)

Güneş baz profili:
- Arazi tipi güneş santralleri, ay ve şehir bazında kW başına saatlik profil olarak alınacak.
- Her güneş tesisinin bu profilden sapması ölçülecek.
- Sapmalar dağıtım şirketi / sayaç okuyan kurum bazında analiz edilecek.

## 8. post1 (22.12 akşam): ikinci gerçek veri çıktısından

- **Üretim sınıfı:**
  - Tüm üretim "çatı" çıkıyordu, çünkü sınıf anahtarın hangi sütundan geldiğine bakıyordu. Sizin sözlüğünüzde uniqueId EIC'e kuralsız bağlı.
  - Artık sınıf değerin kendisine bakıyor: 40Z kalıbındaysa çatı, değilse arazi. Kapsam filtresi zaten böyle çalışıyordu.
  - Tanı "Üretim sınıfı" satırında sayıları ve örnekleri yazar.
- **K6:** önceki ayı olmayan ya da tüm ay sıfır olan sayaçlar artık atlanmıyor. Eksik değişken olmadan kurulan bir modelle skorlanıyorlar; değer yine doldurulmuyor.
- **K9 tüketim:** 15.500 tüketim sayacında güç üstü saat ve toplam 1 TWh'lik aşım görüldü. Bu, gerçek aşımdan çok birim ya da güç tanımı sorununa benziyor.
  - Tanı artık "en yüksek saat ÷ güç" dağılımını, okuyan kurum kırılımını ve 5 örneği yazar.
  - Dağılım 1000 civarında toplanıyorsa sözleşme gücü bazı kayıtlarda MW (ya da başka bir birimle) tutuluyor demektir.
  - Sonuç netleşene kadar K9'un ağırlığını 0 yapıp yeniden skorlayabilirsiniz. Bulgular yine Bulgular sekmesinde görünür.

## 9. post2 (22.12): kullanıcı düzeltmesi

- **Kırpma yalnız üretimde var.**
  - LÜM tüketimi onaylı sayaçla (Ekran 5) aynıdır; tüketimde kırpma yoktur.
  - Bu yüzden "tavan saati" (kırpma izi) yalnız üretimde bakılan bir ölçüt oldu.
  - Tüketimde sözleşme gücünün üstündeki saatler, her iki kaynakta da doğrudan bulgudur.
- **Güç bilgisi kaynağı:** Güç yalnız Ekran 1 LÜM'den alınır. Üretimde `installedPower` (kurulu güç), tüketimde `facilityContractPower` (sözleşme gücü) kullanılır. Onaylı sayaç (Ekran 5) çalıştırmasında da güç Ekran 1'den gelir; Ekran 2'de güç bilgisi yok.

## 10. post3 (22.12 gece): üçüncü gerçek veri çıktısından

- **K6 sıfır aylar:** tüm ayı sıfır olan sayaçlar artık K6'da modellenmiyor. Bunları K8 (sıfır saat) buluyor; K6 aynı sayaçları ikinci kez işaretliyordu.
- **K6 süresi:** aynı genel model artık bir kez kuruluyor. Bir önceki çalıştırmada K6 204 sn sürdü; bu düzeltmeyle süresinin yeniden 20 sn civarına inmesini bekliyorum, henüz gerçek veride ölçülmedi.
- **K9 birim şüphesi:** tüketimde 104 sayacın en yüksek saati sözleşme gücünün 100 katından fazla; toplam ~1 TWh fazlalığın neredeyse tamamı bu sayaçlardan geliyor. Örnek: 250 kW sözleşme gücü, saatte 108.470 kWh. Bu bir veri kaydı hatasıdır (ya değer ya güç yanlış birimde). Bu bulgulara "birim ya da güç kaydı hatası olabilir" notu eklenir.
- **Tanıda iki yeni satır:**
  - Ekran 1'de kaç üretim sayacının tesisat no'lu (40Z olmayan) olduğu. Ekran 4'te tüm üretim değerleri 40Z çıktı.
  - Ayın saatinden fazla saati olan sayaçlar, yani aynı saatte birden çok kayıt olan sayaçlar. Örneğin bir sayaçta 2.880 saat görüldü.

## 11. post4 (23.12): arazi santralleri ve mükerrer saat tanısı

- **Hata düzeltmesi, arazi santralleri:** Tesisat numaralı santrallerde Sayaç ID ve EIC boş geliyor. Sayaç anahtarı boş kaldığı için bu santraller Ekran 1 ve Ekran 4 hesaplarından **sessizce düşüyordu**. "Üretim sınıfı: çatı 34432" satırının ve arazi modeli çıkmamasının nedeni buydu. Artık anahtar sırayla EIC, Sayaç ID, tesisat no; bu santraller "arazi" sınıfında. Bu düzeltmeyle üretim sayaç sayıları artacak.
- **Mükerrer saat tanısı:**

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_duplicates.py --config config.toml --period 2026-11
```

  Yalnız üretim için `--kind production` ekleyin (daha hızlı). Tüketim 74 milyon satır olduğu için birkaç dakika sürer. Rapor `lum_health_reports\lum_duplicates_*.txt` dosyasına yazılır.

## 12. post5 (23.12): çift sayım düzeltmesi

**Mükerrer saat tanısının sonucu:** 2026-11 üretimde 2.081 sayacın 1.498.320 saati çoklanmıştı.

- **Büyük kısım (1.493.280 sayaç-saat):** 08.12 (yarım kalan) ve 21.12 çekimleri aynı sayacı farklı kaynak kimliğiyle getirmiş. Ekran 1 detay kimlikleri çekimler arasında değişiyor.
- **Küçük kısım (5.040 sayaç-saat):** aynı çekimde, Ekran 1'de iki satırı olan sayaçlar iki kez istenmiş.
- Değerlerin %98'i birebir aynı ve Ekran 5'te bu sayaçlar 720 saat. Yani bu bir çift sayım; raporlara da yansıyordu.

**Düzeltme:** saatlik veri artık sayaç başına ayıklanıyor. Her sayaç için en son çekim ve onun tek kaynak kimliği alınıyor. Bu, risk analizini, Analiz ekranı raporlarını ve Ekran 4 görünümünü düzeltir. Çoklanan sayaçların toplamları düşecek; bu düşüş doğru değerdir.

**Takılı kalan "çalışıyor":** Önceki sonuçlarda program kapandığı için yarım kalan çalıştırma artık "yarım kaldı" olarak görünür.

**Kontrol için:** `diagnose_duplicates.py` yeniden çalıştırılırsa 3. bölümde "birden çok satırlı sayaç-saat: 0" görünmeli. 2. bölüm ham veriyi gösterdiği için aynı kalır.
