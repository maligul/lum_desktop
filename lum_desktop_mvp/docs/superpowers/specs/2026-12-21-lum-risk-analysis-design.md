# LÜM Risk Analizi — Tasarım (A yolu: kontrol kataloğu + açıklanabilir skor)

Durum: onaylandı 21.12.2026 (sorular yanıtlandı) · Kaynak: "LÜM Akıllı Kontrol ve Risk Analiz Sistemi İster Dokümanı" + 21.12 yazışması.

## 1. Amaç ve neden

Yılsonu hedefi "yapay zekâ destekli hesaplama". İhtiyaç bir **karar destek listesi**: binlerce LÜM kaydı içinden "şu tesislere bir bakın, olağandışı duruyor" diyebilmek. Kesin "usulsüzlük" hükmü verilmez. Her bulgu **neden** listede olduğunu söyler; operasyon ekibi sonucu yorumlayabilmelidir.

Bugünkü çekim, veri modeli ve BI altyapısı (v0.1.44–v0.1.48) bu işin altyapısıdır.

## 2. Hedefler / hedef olmayanlar / başarısızlık sayılacaklar

**Hedefler**
- Tesis (= sayaç: EIC / meterId; üretimde `uniqueId`) bazında, dönem aralığı için kontrol sonuçları, 0–100 risk skoru, risk seviyesi.
- VKN + Grup No içinde sıradışı tesisler.
- Usulsüzlük kaydı olan VKN-gruplardan öğrenip benzer davranan kayıtsız tesisleri bulmak.
- İster dokümanındaki 6 sayfalık Excel.
- Parametreler (eşikler, ağırlıklar, pencere, en az veri sayısı, grup için en az tesis sayısı, Isolation Forest contamination) dosyada ve ekranda değiştirilebilir.

**Hedef değil (ilk faz)**
- Usulsüzlük kararı.
- Gerçek zamanlı izleme.
- Denetimli model (Random Forest / Logistic Regression), K-Means. Bunlar ister dokümanında "ileri aşama".

**Başarısızlık sayılır**
- Nedeni açıklanamayan bir skor.
- Sayaçların veya satırların çoğalması (yanlış birleştirme).
- Ortak klasöre yazma (sonuçlar yerelde kalır, yayın açıkça istenirse).
- EPYS'e istek atma.

## 3. Kısıtlar

- Veri yalnız mevcut çekimlerden okunur. EPYS isteği yoktur.
- Sütun adları kodda yazılmaz; **Veri Modeli bağları** kullanılır. Bu, ister dokümanının "parametrik sütun" maddesini karşılar.
- Birimler:
  - Ekran 1/4: kWh.
  - Ekran 2/5/6: MWh.
  - Kurulu güç ve sözleşme gücü: kW (sözlükte kW olarak işaretli).
- Büyük tablolar: Ekran 4 ayda yaklaşık 66 M satır. Hesap DuckDB'de, sayaç-ay düzeyine indirilerek yapılır. Saatlik satırlar belleğe alınmaz.
- EXE dağıtımı: scikit-learn ekleneceği için EXE yaklaşık 30–40 MB büyür. Kütüphane yoksa Isolation Forest kontrolü "kullanılamıyor" der, diğer kontroller çalışır.

## 4. Seçilen yaklaşım ve alternatifler

| Yol | Ne | Neden seçilmedi / seçildi |
|---|---|---|
| **A — Kontrol kataloğu + açıklanabilir skor** | Adlı, ayarlı kurallar; Isolation Forest katalogda bir kontrol; skor ağırlıklı toplam; her satırda tetiklenen kontroller | **Seçildi (21.12).** Her bulgu savunulabilir; yeni kontrol eklemek kolay; ML gereği de karşılanır |
| B — Önce ML | Değişkenler → Isolation Forest → skor, açıklama sonradan | Neden sorusu zor; bariz hatalar modelde kaybolabilir |
| C — Yalnız BI ekranı | Her kontrol kayıtlı rapor | Isolation Forest, skor ve Excel paketi yapılamaz |

## 5. Kavramlar

- **Bölge** (22.12 düzeltmesi): bu belgede ve uygulamada "bölge" = **sayaç okuyan kurum = dağıtım bölgesi**. Ekran 2'deki `region` alanı her kayıtta "TR1" olduğu için kullanılmaz; akran grubunun coğrafi alt düzeyi **şehir**dir (Ekran 2 `city.value`).

- **Tesis**: sayaç (EIC; yoksa meterId; üretimde `uniqueId`). Tesisi VKN + Grup No, okuyan kurum, kaynak türü, perakende ile o dönemin **sayaç kartı** (v0.1.48) bağlar.
- **Değişken tablosu (sayaç-ay)**: her sayaç ve her ay için tek satır. Bunu "veri hazırlama modu" üretir (eski v0.1.49 maddesi buraya katıldı). Sütunlar ister dokümanı §5'tekiler:
  - ortalama, maks, min ve std saatlik üretim/tüketim
  - değişkenlik oranı (std/ort)
  - sıfır saat oranı
  - saatlik değişim ortalaması (|Δ| önceki saate göre)
  - önceki aya ve geçen yılın aynı ayına göre değişim
  - kurulu güç oranı, kapasite faktörü (üretim / (kurulu güç × saat))
  - sözleşme gücü oranı
  - gece üretimi oranı (güneş)
  - grup ortalaması, gruptan sapma ve grup içi sıra
  - geçmiş usulsüzlük sayısı (VKN-grup, sayaç)
- **Kontrol**: değişken tablosu (gerekirse saatlik veri) üzerinde çalışan, adı ve ayarları olan kural. Her tesis-ay için şunları üretir:
  - `skor` (0–1)
  - `tetiklendi` (evet/hayır)
  - `neden` (Türkçe cümle, ör. "Gece 22–05 arası 41 saat veriş (aylık üretimin %6'sı)")
- **Risk skoru** = 100 × Σ(ağırlık × kontrol skoru) / Σ ağırlık. Seviyeler: 0–30 Düşük, 31–60 Orta, 61–80 Yüksek, 81–100 Çok Yüksek (eşikler ayarlı).
- **Akran grubu**: okuyan kurum (dağıtım bölgesi) × kaynak türü (isteğe bağlı + şehir). Sapma dayanıklı z-skoruyla ölçülür: (x − medyan) / (1,4826 × MAD). Grupta en az N tesis yoksa (varsayılan 10) akran kontrolü o tesis için "yetersiz akran" der ve skor üretmez.

## 6. Kontrol kataloğu (ilk faz: 8 kontrol)

| # | Kontrol | Veri | Tetik (varsayılan) |
|---|---|---|---|
| K1 | **Gece güneş üretimi** | Ekran 4 saatlik üretim, kaynak türü güneş | Gece penceresinde veriş > 0 olan saat sayısı ≥ 3 veya gece üretimi aylık üretimin ≥ %1'i |
| K2 | **Akran sapması** | Kapasite faktörü (Ekran 1 aylık + kurulu güç) ve kW başına saatlik üretim (Ekran 4) | Akran grubunda \|dayanıklı z\| ≥ 3,5 |
| K3 | **Dönemsel sıçrama** | Sayaç-ay üretim/tüketim | Önceki aya veya geçen yılın aynı ayına göre değişim ≥ %300 ya da ≤ −%75 (taban: önceki değer ≥ en az eşik, sıfıra bölme yok) |
| K4 | **Grup içi sapma** | Aynı VKN + Grup No içindeki sayaçlar | Grupta en az 3 sayaç ve tesisin kW başına üretimi grup medyanından \|z\| ≥ 3 |
| K5 | **Usulsüzlük karşılaştırma** | Usulsüzlük tablosu (aylık, VKN-grup, EIC) + Ekran 5 onaylı saatlik | (a) Kayıtlı tesislerde öncesi (varsayılan 3 ay) ↔ sırası profil değişimi ölçülür. (b) Aynı değişim imzasını kayıtsız tesislerde arar: öncesi/sonrası oranı kayıtlıların medyanına yakın olanlar |
| K6 | **Isolation Forest** | Değişken tablosu (sayısal sütunlar, standartlaştırılmış), kaynak türü ayrı modeller | En yüksek %contamination (varsayılan %2) anomali. Skor = normalize anomali skoru |
| K7 | **Kurum bazında sayı sıçraması** | Okuyan kurum başına sayaç sayısı ve VKN-grup sayısı | Önceki aya göre ≥ %20 veya ≥ 50 adet değişim. Kurum düzeyinde bulgu; o ay kuruma yeni eklenen veya düşen tesisler listelenir |
| K8 | **Sıfır saat oranı** | Ekran 4 saatlik | Sıfır üretim/tüketim saat oranı, akran grubunun 95. yüzdeliğinin üstünde ve ≥ %50 (güneşte gece saatleri hariç) |

Usulsüzlük kayıtları **aylık** ve VKN + Grup No bazlıdır (bazen tesisat no); saatlik usulsüzlük verisi yoktur (21.12 teyit). Usulsüzlük akışı (K5) 21.12 tarifine göre:
1. Usulsüz VKN + Grup No'lar alınır.
2. Ekran 1'den bu gruplara ait EIC'ler bulunur.
3. Onaylı sayaç saatlik verisinden (Ekran 5; meterId/EIC eşlemesi) usulsüzlük öncesi ve sırası alınır.
4. Değişim imzası çıkarılır ve kayıtsız tesislerde aranır.

Usulsüzlüğün bedelsiz üretim / kaçak kırpma hesabı EPYS'in başka bir modülünde yapılır, bizim verimizde yoktur. K5 tutar değil **davranış değişimi** ölçer.

Not: Ekran 5 verisi istenen aylar için çekilmiş olmalıdır. Eksikse K5 "öncesi verisi yok: <ay>" der.

## 7. Ekran: "8 Risk Analizi"

```
Dönem: [2026-06 … 2026-11]  Tür: [Üretim ▾]  [Ayarlar…] [Çalıştır] [İptal] [Excel'e aktar]
┌ Kontroller ───────────────────────────┐┌ Tesis risk listesi ───────────────────────────────────────┐
│ ☑ K1 Gece güneş üretimi   ağırlık 3   ││ Risk  Seviye  EIC  VKN  Grup  Kurum  Kaynak  Tetiklenen   │
│ ☑ K2 Akran sapması        ağırlık 2   ││ 91    Ç.Yük.  …    …    …     …      Güneş   K1, K2, K6   │
│ …                                     ││ (satır seçilince altta: her kontrolün neden cümlesi,      │
└───────────────────────────────────────┘│  tesisin son 12 ayı grafiği)                              │
                                         └───────────────────────────────────────────────────────────┘
Sekmeler: Tesis risk listesi · Saatlik anomaliler · VKN-Grup özeti · Kurum bulguları · Usulsüzlük karşılaştırması · Model istatistikleri
```

- Hesap arka planda yürür, iptal edilebilir, adım adım ilerleme gösterir. Saatlik tablolar dönem dönem işlenir (Safe Stop ile güvenli durdurma bu işe dahildir).
- Sonuç yerel önbelleğe Parquet olarak yazılır. Ekranda yeniden açılabilir. İsteğe bağlı olarak "Ortak klasöre yayınla" (v0.1.42 yayın kuralları).
- **Excel** (ister dokümanı §11):
  1. Genel Özet
  2. Tesis Risk Listesi
  3. Saatlik Anomaliler
  4. VKN-Grup Analizi
  5. Usulsüzlük Karşılaştırması
  6. Model İstatistikleri
  - Model İstatistikleri sayfası şunları içerir: kontrol başına tetiklenme sayıları, usulsüzlük yakalama oranı (§9 soruları), yüksek risk grubundaki usulsüzlük yoğunluğu, kullanılan parametreler.
- Sonuç BI ekranında da kullanılabilir: risk sonucu bir tablo olarak alan listesine eklenir ("Risk · Tesis-ay"). Bağları sayaç/EIC, dönem ve VKN-grup üzerindendir. Böylece kullanıcı kendi kırılımlarını yapar.

## 8. Ayarlar

- `config.example.toml` dosyasına yeni `[risk]` bölümü eklenir. Bu bölümde:
  - kontrol ağırlıkları ve eşikleri
  - gece penceresi
  - akran grubu tanımı (bölge dahil mi)
  - en az veri saati (varsayılan 500 saat/ay)
  - en az akran sayısı (10) ve en az grup sayısı (3)
  - contamination (0,02)
  - seviye eşikleri
- Kullanıcı kendi `config.toml` dosyasını düzenler. Ekrandaki **Ayarlar…** penceresi o çalıştırma için değiştirir ve "varsayılan yap" ile kişisel ayar dosyasına yazar.
- Her sonuç, kullanılan ayarların kopyasını taşır. Bu, Model İstatistikleri sayfasında görünür; sonuç tekrarlanabilir olur.

## 9. Fazlar

| Sürüm | İçerik |
|---|---|
| **v0.1.49** | Değişken tablosu (veri hazırlama: sayaç-ay, dönem dönem, iptal/Safe Stop) · K1, K2, K3, K4, K7, K8 · risk skoru · Risk ekranı (liste + neden + VKN-grup özeti + kurum bulguları) · Excel sayfa 1–4 · tanı betiği |
| **v0.1.50** | K6 Isolation Forest (scikit-learn, EXE'ye dahil) · K5 usulsüzlük karşılaştırma · Excel sayfa 5–6 · başarı göstergeleri (§16) · risk sonucunun BI alan listesine eklenmesi |
| sonra | Mevsimsel profil (aynı ayın çok yıllı ortalaması), denetimli modeller, ortak klasöre zamanlanmış rapor |

## 10. Kararlar

**Kullanıcının kararları**
- A yolu.
- Tesis = sayaç (EIC = meterId; `uniqueId`).
- 8 kontrolün hepsi ilk faza.
- Usulsüzlük akışı yukarıdaki gibi.
- Amaç "bakılacaklar listesi".

**Benim kararlarım (düzeltilebilir)**
- Dayanıklı z (medyan/MAD): uç değerler grubu bozmasın diye.
- Ağırlıklı ortalama skor.
- Seviye eşikleri ister dokümanındaki gibi.
- K6'da kaynak türü başına ayrı model: güneş ile rüzgâr aynı dağılımda değil.
- K3'te sıfıra bölme yerine taban eşiği.
- Saatlik hesap sayaç-ay düzeyine indirilerek yapılır; "Saatlik anomali listesi" yalnız tetiklenen kontrollerin işaret ettiği saatleri (K1 gece saatleri, K8, K6'nın saatlik modu v0.1.50) içerir. 66 M satırın hepsi listelenmez.

**Kullanıcıya soru (§11)**

## 11. Yanıtlanan sorular (21.12)

1. **Güneş değeri:** `sourceType` = "Güneş" (tanı betiği değerleri listeler, ayarda `solar_source_types = ["Güneş"]`).
2. **Gece penceresi:** sabit 22:00–05:00 yerel saat (ayar `night_hours = [22, 23, 0, 1, 2, 3, 4]`).
3. **Akran grubu:** okuyan kurum (dağıtım bölgesi) × kaynak türü × şehir. Şehir onaylı sayaçtan (Ekran 2 `city.value`; `region` hep "TR1" olduğu için kullanılmaz) aynı dönem ve sayaç ile alınır. Grupta en az N tesis yoksa önce şehir, sonra kaynak türü düşürülerek daha geniş gruba geçilir (kurum × kaynak türü → kaynak türü). Neden cümlesi hangi grubun kullanıldığını söyler.
4. **Tüketim de skorlanır.** Tüketimde güç ölçüsü sözleşme gücüdür (`facilityContractPower`): kW başına tüketim, yük oranı (ort/sözleşme gücü), en yüksek saatin sözleşme gücüne oranı. K1 (gece güneş) yalnız üretimde çalışır.
