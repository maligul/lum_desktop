# LÜM — Veri Modeli ve BI Analiz Çalışma Alanı (tasarım)

15.12.2026 · Durum: onay bekliyor · Seçilen yol: **A — Veri modeli + alan listesi**

## 1. Amaç ve neden

LÜM verisi (Ekran 1 aylık özet, 2 onaylı sayaç, 4 saatlik, 5/6 onaylı sayaç
saatlik) ekipte kodsuz raporlanacak, konu alanları kolayca birleştirilecek,
pivot ve grafik yapılacak, ML / ileri analiz için kontrollü veri
hazırlanacak. **Nihai hedef:** tesis, sayaç okuyan kurum ve perakende şirket
bazında aylık, yıllık ve saatlik **anomali tespiti** (ayrıntılı iş planı bu
altyapıdan sonra).

Kullanıcının bugünkü analiz ekranına itirazları:
- Çok sayıda benzer düğme (Aç, Çalıştır, Kaydet, Hazır…); ne yaptıkları belirsiz.
- Hazır paketler (1+2, 4+5) istenmiyor: tablolar müstakil, birleştirme kullanıcının kararı.

Oracle BI'dan beğenilen: sütunların bir listede durması, listeden alıp
kullanmak, formülü sütunun detayından yazmak. Beğenilmeyen: iki konu alanını
tek raporda birleştirmenin zorluğu.

## 2. Hedefler

1. **Veri Modeli** (bugünkü Sütun Sözlüğü'nün evrimi): her tablonun tüm
   sütunları tek ızgarada; görünen ad, ortak alan, rol, birim, toplama satır
   içinde düzenlenir. **Ortak alanlar** (tesis, sayaç, EIC, okuyan kurum,
   perakende şirket, dönem, saat …) bir kez tanımlanır, değer eşitleme kuralı
   ile.
2. **Analiz**: solda alan listesi; alanlar Satırlar / Sütunlar / Değerler /
   Filtre raflarına alınır; sonuç Tablo ve Grafik olarak görünür.
3. **Konu alanlarını birleştirme ayrı bir adım değildir**: farklı tablolardan
   alan seçilince motor her tabloyu ortak alan düzeyinde özetler ve yan yana
   koyar (drill-across). Satır çoğalması bu yolla yapısal olarak imkânsızdır.
4. Hesaplanan alan: satır düzeyinde (tek tablo) ve özet düzeyinde (tablolar
   arası, ör. Fark = Σ Üretim − Σ Onaylı).
5. **Veri hazırlama** modu: satır düzeyinde, denetimli birleştirme ve
   Parquet/CSV çıktısı (ML girdisi).
6. Kayıtlı raporlar (kişisel / ortak), dışa aktarma ve ortak klasöre yayın.

## 3. Hedef dışı

- Hazır analiz paketleri (1+2, 4+5 tarifleri kaldırılır).
- Oracle DV entegrasyonu (CSV/Parquet yayını zaten var; gerekirse sonra).
- Anomali algoritmaları (bu altyapının üzerine ayrı plan).
- Görünen adın ya da sütun adı benzerliğinin kendiliğinden birleştirme
  anlamına gelmesi: yalnız **açıkça atanmış ortak alan** birleştirir.

## 4. Başarısızlık sayılacaklar (anti-hedefler)

- Kullanıcıya haber vermeden satır çoğalması veya yanlış eşleşme.
- Ortak alanı atanmamış bir sütun yüzünden sessizce boş/yanlış sonuç
  (açıklayıcı uyarı verilmeli).
- Bugünkü kadar çok ve benzer düğme.
- Arayüzün sorgu/hesap sırasında donması.
- Mevcut sözlük kayıtlarının ve geçmişinin kaybolması.

## 5. Kısıtlar

- Windows, Python 3.14, PySide6, DuckDB; EXE dağıtımı; Python'u olmayan
  ekip makineleri; veri ortak klasörde (SMB) Parquet.
- Ölçek: saatlik tüketim ~66 M satır/ay, onaylı sayaç saatlik ~55 M satır/ay.
- EPYS'e uygulama dışında istek yok; bu çalışma yalnız yerel/ortak veriyle.
- Sözlük ortak dosya: revizyon, kilit, geçmiş ve geri alma korunur.

## 6. Yaklaşımlar (karar: A)

| | Yaklaşım | Kazanç | Bedel |
|---|---|---|---|
| **A ✔** | Veri modeli (ortak alanlar) + alan listesi + otomatik drill-across | İki şikâyeti de çözer; anomali kırılımları = ortak alanlar | En büyük iş; aşamalı |
| B | Bugünkü adım adım motor + sade ekran + sözlükten anahtar önerisi | Az iş | Kullanıcı yine "birleştirme" düşünür; karmaşa yarıya iner |
| C | Masaüstü veri hazırlar, rapor Oracle DV'de | En az masaüstü işi | Öncelik masaüstü; saatlik veri DV'ye sığmayabilir; anomali yine masaüstünde |

Kullanıcı A'yı seçti (15.12).

## 7. Tasarım

### 7.1 Kavramlar

- **Tablo (konu alanı):** bir (grup, veri türü) çifti; ör. "Aylık Üretim
  Özeti (1)", "Onaylı Sayaç Normalize (2)", "Saatlik Tüketim (4)". Hangi
  çekimin okunacağı bugünkü kurallarla: aylıkta dönemin en yeni çekimi,
  saatlikte kaynak başına en yeni (latest_per_source).
- **Alan:** tablonun bir sütunu. Rolü: **Boyut** (kırılım), **Ölçü**
  (toplanır), **Zaman**, **Metin/Not**.
- **Ortak alan:** tablolar arası aynı anlamı taşıyan boyut. Kaydı:
  anahtar (ör. `meter_id`), Türkçe adı, değer eşitleme kuralı, (zaman için)
  kademe. Bir tabloda en fazla bir sütun aynı ortak alana bağlanır.
- **Değer eşitleme kuralları** (v0.1.43 `key_sql` kuralları): `text`
  (kırp + büyük harf + İ→I), `number` (metin sayıları dahil), `meter_id`
  (metin, kırpılmış), `month`, `day`, `hour` (yerel saat, `+03:00` / `Z`
  farkı giderilir).
- **Zaman kademesi:** saat → gün → ay → yıl. Saatlik bir tablo ay ya da yıl
  ortak alanıyla da kırılabilir (toplanarak). Aylık tablo saate inemez
  (uyarı).

Başlangıç ortak alanları (kullanıcı ekleyebilir):

| Anahtar | Ad | Kural |
|---|---|---|
| `meter_id` | Sayaç | meter_id (metin) |
| `eic` | EIC | text |
| `facility_id` | Tesis | text |
| `reading_company` | Sayaç okuyan kurum | text |
| `retail_company` | Perakende şirket | text |
| `period_month` | Dönem (ay) | month |
| `hour` | Saat | hour (kademe: gün/ay/yıl türetilir) |

`meter_id` ve `period_month` anahtarları bugün 3. ekranda kullanılıyor;
aynen korunur.

### 7.2 Veri Modeli ekranı (Sütun Sözlüğü'nün yerine)

```
┌ Tablolar ───────────┐┌ Aylık Üretim Özeti (1) · production ───────────────────────────┐
│ Aylık özet (1)      ││ Ham sütun    Görünen ad      Ortak alan   Rol    Birim  Toplama │
│  ▸ Üretim           ││ meterId      Sayaç No        Sayaç ▾      Boyut         —       │
│  ▸ Tüketim          ││ supply       Üretim          —            Ölçü   kWh    Toplam  │
│ Onaylı sayaç (2)    ││ period       Dönem           Dönem (ay)▾  Zaman         —       │
│ Saatlik (4)         ││ …                                                              │
│ …                   │├────────────────────────────────────────────────────────────────┤
│ ★ Ortak alanlar     ││ [Eşleşme kontrolü…]   Kaydedilmemiş değişiklik: 3   [Kaydet]   │
└─────────────────────┘└────────────────────────────────────────────────────────────────┘
```

- Sol: tablolar ağacı; en altta **★ Ortak alanlar** kaydı (anahtar, ad,
  kural; ekle/düzenle; bir ortak alanın hangi tablolarda hangi sütuna
  bağlı olduğu listesi).
- Sağ: seçili tablonun **tüm** sütunları (ham ad, örnek değer, tür,
  görünen ad, ortak alan ▾, rol ▾, birim, varsayılan toplama, açıklama).
  Satır içinde düzenlenir; tek **Kaydet** tüm değişiklikleri tek revizyon
  olarak yazar (çakışmada bugünkü gibi uyarır). Geçmiş / geri al korunur.
- **Eşleşme kontrolü:** bir ortak alan için iki tablo seçilir; son çekimler
  üzerinde eşitleme kuralıyla eşleşen / eşleşmeyen / tekrar eden değer
  sayıları gösterilir (v0.1.43 `audit_join`). Örn. Ekran 4 `eic` ↔ Ekran 5
  `meterEic` gerçekten aynı mı, burada görülür.
- Mevcut uyarı metni ("Aynı ad tek başına JOIN anlamına gelmez") yerine:
  "Yalnız ortak alan atanmış sütunlar tablolar arasında eşleştirilir."
- Saklama (geriye uyumlu): `metadata/column_dictionary.json` **schema_version
  1 olarak kalır**; kayıtlara yeni anahtarlar (`role`, `description`) eklenir —
  v0.1.45 okuyucusu kayıtlardaki ek anahtarlara izin veriyor, eski EXE'ler
  ortak sözlüğü okumaya devam eder. Ortak alan kaydı ayrı dosyada:
  `metadata/common_fields.json` (aynı revizyon/kilit/geçmiş düzeni).
  Bilinen sınır: eski sürümden bir sütun düzenlenirse o sütunun `role` /
  `description` değeri düşer; dağıtım notunda "sözlüğü yeni sürümden
  düzenleyin" denir.

### 7.3 Analiz ekranı

```
┌ Alanlar [ara…] ──┐┌ Dönem: [2026-11 ▾] [+]     [Yeni] [Raporlar ▾] [Kaydet] [Dışa aktar ▾] ┐
│ ★ Ortak alanlar  ││ Satırlar: [Okuyan kurum] [Dönem]          Sütunlar: [ ]               │
│   Sayaç          ││ Değerler: [Σ Üretim (1)] [Σ Onaylı Üretim (2)] [ƒ Fark]               │
│   Okuyan kurum   ││ Filtre:   [Okuma tipi = Uzaktan]                                      │
│   …              │├───────────────────────────────────────────────────────────────────────┤
│ ▸ Aylık Üretim(1)││  Tablo │ Grafik                    ⏳ çalışıyor…  [İptal]              │
│ ▸ Onaylı Sayaç(2)││  kurum   dönem    Σ Üretim   Σ Onaylı   Fark                          │
│ ▸ Saatlik (4)    ││  …                                                                    │
└──────────────────┘└───────────────────────────────────────────────────────────────────────┘
```

- **Alan listesi:** üstte ★ ortak alanlar (tüm tablolar için geçerli
  boyutlar), altında her tablo ve alanları (görünen adlarla, rol ikonu).
  Çift tıklama veya sürükleme ile rafa eklenir; sağ tık: *Hesaplanan alan
  ekle*, *Filtre ekle*.
- **Raflar:** Satırlar, Sütunlar (pivot), Değerler (ölçü + toplama; varsayılan
  toplama sözlükten), Filtre. Değer çipine tıklayınca toplama değişir.
- **Düğmeler yalnızca:** Yeni · Raporlar ▾ (aç / sil) · Kaydet · Dışa aktar ▾
  (Excel, CSV, Parquet, Ortak klasöre yayınla). Hazır paket yok.
- **Çalıştırma:** raf değişince otomatik (gecikmeli) çalışır; çalışırken
  İptal görünür. Tahmini girdi büyükse (saatlik tablolar) otomatik
  çalıştırma durur ve tek bir **Çalıştır** düğmesi görünür.
- **Çapraz tablo kuralı (drill-across):**
  1. Değerlerdeki her ölçünün tablosu belirlenir.
  2. Satır/Sütun/Filtre boyutları her tablo için çözülür: ortak alan ise o
     tablodaki bağlı sütun (eşitleme kuralıyla); tablonun kendi alanıysa
     yalnız o tablo için geçerlidir.
  3. Bir ölçü, tablosunda karşılığı olmayan bir boyutla kırılamaz → çip
     üzerinde açık uyarı ("Onaylı Sayaç (2) 'Okuma tipi' ile kırılamaz;
     ortak alan değil"). Rapor yine çalışır, o hücreler boş kalır.
  4. Her tablo kendi boyut düzeyinde ayrı özetlenir, sonra boyut değerleri
     üzerinden FULL OUTER JOIN ile yan yana konur. Satır çoğalması olmaz.
  5. Zaman kademesi: saatlik tablo, istenen kademeye toplanarak katılır.
- **Dönem seçici:** üstteki Dönem listesi tüm tablolara uygulanır (her
  tablonun `_lum_period` değeri; ortak alan gerekmez). Birden çok dönem
  seçilebilir (bugünkü gibi dönem dönem birleştirilir).
- **Filtre kapsamı:** ortak alan üzerindeki filtre tüm tablolara, bir tablonun
  kendi alanı üzerindeki filtre yalnız o tablonun ölçülerine uygulanır
  (çipte "yalnız: Onaylı Sayaç (2)" yazar).
- **Hesaplanan alanlar:** Türkçe Excel söz dizimi (v0.1.42 formül dili,
  48 fonksiyon, pencere fonksiyonları). Satır düzeyi (tek tablo, Değerler'de
  toplanır) veya özet düzeyi (tablolar arası, toplanmış değerler üzerinde).
- **Grafik:** sonuçtan çizgi / sütun (ilk boyut x ekseni, ölçüler seri).
- **Kayıtlı raporlar:** kişisel (yerel) ve ortak (ortak klasör); v0.1.43
  `AnalysisTemplateStore` genişletilir (yeni şema). v0.1.43 analizleri
  "Veri hazırlama" moduna aktarılır.

### 7.4 Veri hazırlama modu

Analiz ekranında bir sekme: bir **ana tablo** seçilir; diğer tablolar
**ortak alanlar üzerinden** satır düzeyinde eklenir (sol birleştirme
varsayılan). v0.1.43 eşleşme denetimi korunur: satır çoğalacaksa sayılar
gösterilir, onay istenir. Hesaplanan sütunlar, satır filtresi, sütun seçimi;
çıktı Parquet/CSV (yerel veya ortak klasör konu başlığı altında). ML ve
anomali çalışmalarının girdisi.

### 7.5 Motor ve performans

- Kaynak SQL, kolon ipuçları, `latest_per_source`, okuma kirası ve
  sonucun yerel Parquet'e yazılması (v0.1.43 `materialize`) aynen kullanılır.
- Her tablo için özet, tablonun kendi sorgusunda yapılır (toplama
  aşağı itilir); ham saatlik satırlar birleştirilmez.
- DuckDB bellek sınırı ve yerel geçici klasör (taşma) ayarı.
- Uzun sorgularda İptal (mevcut `QueryCancel`). Dönem dönem parçalı
  çalışma ve Güvenli Durdur (eski v0.1.44 planı) Faz 4'te.

## 8. Aşamalar

| Faz | Sürüm | İçerik | Kullanıcının göreceği |
|---|---|---|---|
| 1 | v0.1.46 | Sözlük şema v2 + ortak alan kaydı + Veri Modeli ekranı (ızgara, toplu kaydet, eşleşme kontrolü) | Sözlük işi tablo tablo, hızlı |
| 2 | v0.1.47 | Analiz: alan listesi, raflar, drill-across motoru, hesaplanan alan, filtre, pivot, tablo; eski analiz ekranı ve hazır paketler kaldırılır | Yeni analiz ekranı |
| 3 | v0.1.48 | Grafik, kayıtlı raporlar, dışa aktarma/yayın | BI döngüsü tamam |
| 4 | v0.1.49 | Veri hazırlama modu, saatlik için parçalı çalışma + Güvenli Durdur | ML girdisi |

Çekimi ayrı süreçte çalıştırma (UI donması) bu sıradan bağımsızdır; gerekirse
araya girer.

## 9. Kullanıcının kararları (15.12)

- Yol A; masaüstü öncelikli, Oracle DV gerekirse sonra.
- Hazır paketler olmayacak; tablolar müstakil, birleştirme kullanıcının.
- Sütun eşitleme/eşleşme sözlük üzerinden.
- Anomali kırılımları: tesis, sayaç okuyan kurum, perakende şirket; aylık,
  yıllık, saatlik.

## 10. Uygulayıcıya bırakılanlar / benim kararlarım

- Ortak alan anahtarlarının İngilizce snake_case olması (`meter_id`,
  `period_month` mevcut kodla uyum); ekranda Türkçe ad görünür.
- Otomatik çalıştırma eşiği (tahmini satır sayısı), gecikme süresi.
- Grafik kütüphanesi: PySide6 QtCharts (EXE'ye dahil edilebilirse), yoksa
  matplotlib-qt.
- Izgaradaki örnek değerler: tablonun en yeni çekiminden ilk birkaç satır
  (arka planda, okuma kirasıyla).
- Rol varsayılanları: sayısal + ortak alan yok → Ölçü; ortak alan var →
  Boyut; tarih/saat → Zaman; diğer → Boyut.
- v0.1.43 hazır tarifleri ve bugünkü 5 sekmeli analiz ekranı Faz 2'de
  kaldırılır (motor parçaları kalır).

## 11. Açık sorular (kullanıcıdan)

- Tesis, sayaç okuyan kurum ve perakende şirket bilgisi hangi tabloların hangi
  sütunlarında? (Sözlük tanımlaması sırasında kullanıcı belirleyecek.)
