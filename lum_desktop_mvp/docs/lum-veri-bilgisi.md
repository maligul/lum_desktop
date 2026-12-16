# LÜM veri bilgisi ve sözlük önerisi

17.12.2026 · Kaynak: kullanıcının açıklamaları (16–17.12) ve şema dökümü
(`dump_lum_schemas.py`, 2026-11). Bu belge v0.1.46 Veri Modeli ekranındaki
**öneri listesinin** kaynağıdır; kullanıcı ızgarada onaylar ya da düzeltir.

Kısaltmalar · **Rol:** B = Boyut (kırılım), Ö = Ölçü, Z = Zaman, M = Metin/Not,
T = Teknik (alan listesinde varsayılan gizli) · **Toplama:** sum, avg, max,
dc = distinct_count, — = none · `?` = kullanıcıya soruldu.

## 1. İş bağlamı

- Sayaç okuyan kurumlar EPYS'e sayaç bazında üretim/tüketim verisini, sayacın
  ait olduğu VKN + Grup No'yu ve perakende şirket (tedarikçi) portföyünü
  girer. Analizlerin amacı bu girişlerin kontrolü: anormal ya da fraud olabilecek
  girişleri bulmak, veri kalitesini artırmak.
- Sayaç → VKN + Grup No / okuyan kurum ilişkisi **dönem içinde tektir**,
  dönemden döneme değişebilir (devir ayın 1'inden geçerli).
- **Perakende şirket ay içinde değişebilir:** Ekran 2'de aynı sayaç için iki
  satır olur; `effectiveDateStart` / `effectiveDateEnd` hangi tarihler
  arasında hangi şirkette olduğunu söyler (`effectiveDate` iki satırda da aynı).
- Ekran 1 verisi, EPYS'te Ekran 2'deki ham sayaç verisinden akar; arada kırpma
  olabilir, farklar olabilir. **Ekran 2 kayıplı veriş/çekiş (`lossesSupply`,
  `lossesWithdrawal`) = LÜM üretim/tüketim karşılığıdır**; `supply` /
  `withdrawal` kayıpsız haldir.
- Ekran 4 = Ekran 1 üretim/tüketiminin saatlik kırılımı. Ekran 5 = Ekran 2'nin
  saatlik kırılımı. Ekran 6 = üç zamanlı (gündüz/puant/gece).

## 2. Değer eşitleme kuralları (yeni olanlar)

| Kural | Tanım | Kullanım |
|---|---|---|
| `eic_to_meter_id` | EIC'nin ilk 4 karakteri silinir (40Z, 40X, 40Z1 …), kalanın solundaki sıfırlar atılır, son karakter (kontrol hanesi) kesilir. Sonuç yalnız rakam değilse NULL. | `eic` taşıyan ama `meterId` taşımayan tabloları (Ekran 4, usulsüzlük) `meter_id`'ye bağlamak |
| `eic_or_installation` | `uniqueId` 40 ile başlayan EIC biçimindeyse EIC; değilse tesisat no (kurumun verdiği id; `meterId` ve `eic` boş gelir) | Ekran 1 üretim `uniqueId` |
| `vkn` | metin, kırpılmış; sayı gelirse 10/11 haneye baştaki sıfırlarla tamamlanır | `taxNo` |
| `text_id` | sayısal kimlik metne çevrilir (`groupNo` BIGINT, kurum/perakende id) | Grup No, kurum id |

Doğrulama: Veri Modeli'nde **Eşleşme kontrolü** ile `eic_to_meter_id(eic)` ↔
`meterId` aynı tablonun satırlarında (Ekran 1 tüketim, ikisi de var) kontrol
edilir; tutma oranı raporlanır.

## 3. Ortak alanlar (öneri)

| Anahtar | Ad | Kimlik sütun(lar)ı | Etiket sütunu |
|---|---|---|---|
| `meter_id` | Sayaç | `meterId` (Ekran 1, 2, 5, 6); `eic` → `eic_to_meter_id` (Ekran 4, usulsüzlük) | `meterName` / `name` |
| `eic` | EIC | `eic`, `meterEic`; üretimde `uniqueId` (yalnız EIC biçimi) | — |
| `detail_id` | Detay kaydı | Ekran 1 `id` ↔ Ekran 4 `_lum_parent_detail_id` | — |
| `vkn` | VKN | `taxNo` | — |
| `facility_group` | Tesis grubu | `taxNo` + `groupNo` (bileşik) | — |
| `reading_company` | Sayaç okuyan kurum | `meterReadingCompanyId` (1, 4); `meterReadingCompany.key` (2) | `meterReadingCompany` / `.value` |
| `retail_company` | Perakende şirket | `organizationId` (1, 4 tüketim); `organization.key` (2) | `organizationName` / `.value` |
| `facility_type` | Üretim tesis tipi | `productionFacilityType` (5.1.h, 5.1.d, 5.1.ç …) | — |
| `source_type` | Kaynak türü | `sourceType` (güneş, rüzgâr …) | — |
| `period_month` | Dönem | `period`, `_lum_period`, Ekran 2 `effectiveDate` | — |
| `hour` | Saat | Ekran 4/5 `effectiveDate` | — |

Ortak alanın **etiket sütunu**: alan listesinde ad gösterilir, eşleştirme
kimlikle yapılır (kurum adı yazımı değişse de eşleşme bozulmaz).

## 4. Tablo tablo öneri

### Ekran 1 · Aylık özet · üretim (`monthly_summary/production`)

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan | Not |
|---|---|---|---|---|---|---|
| id | Detay ID | B | number | — | detail_id | saatlik isteğin anahtarı |
| period | Dönem (tarih) | Z | period | — | period_month | |
| version | Versiyon | B | text | — | | `?` |
| meterReadingCompanyId | Sayaç Okuyan Kurum ID | B | text | dc | reading_company | |
| meterReadingCompany | Sayaç Okuyan Kurum | B | text | — | (etiket) | |
| taxNo | VKN | B | text | dc | vkn, facility_group | metin kalmalı |
| groupNo | Grup No | B | text | — | facility_group | tek başına kimlik değil |
| sourceType | Kaynak Türü | B | text | — | source_type | |
| productionFacilityType | Üretim Tesis Tipi | B | text | — | facility_type | 5.1.x maddesi |
| is51C | 5.1.c Kapsamında | B | text | — | | |
| is51D | 5.1.d Kapsamında | B | text | — | | |
| installedPower | Kurulu Güç | Ö | power | sum | | tesisler arası toplanır, dönemler arası toplanmaz |
| supply | Üretim | Ö | measure | sum | | kWh |
| withdrawal | Tüketim (üretim tesisi) | Ö | measure | sum | | |
| uniqueId | EIC / Tesisat No | B | text | dc | eic (yalnız EIC biçimi) | tesisat no ise meterId boş |
| meterId | Sayaç ID | B | meter_id | dc | meter_id | ETSO kodu ile aynı |
| _lum_facility_group_detail_id | Tesis Grup Detay ID | T | number | — | | |

### Ekran 1 · Aylık özet · tüketim (`monthly_summary/consumption`)

Üretimle aynı olanlar: id, period, version, meterReadingCompany(Id), taxNo,
groupNo, meterId, _lum_facility_group_detail_id.

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan | Not |
|---|---|---|---|---|---|---|
| organizationId | Perakende Şirket ID | B | text | dc | retail_company | |
| organizationName | Perakende Şirket | B | text | — | (etiket) | |
| tariffType | Tarife Tipi | B | text | — | | |
| skttStatus | SKTT Durumu | B | text | — | | son kaynak tedarik tarifesi |
| eic | EIC | B | text | dc | eic, meter_id (eic_to_meter_id) | tüketimde hep EIC |
| facilityContractPower | Sözleşme Gücü | Ö | power | sum | | tesisler arası |
| withdrawal | Tüketim | Ö | measure | sum | | |
| availableCapacity | Mevcut Limit | Ö | measure | sum | | **stok**: dönemler arası toplanmaz (yıllıkta son dönem) |
| additionalLimit | Limit Değişimi | Ö | measure | sum | | +/− düzeltme (akış) |
| newLimit | Yeni Limit | Ö | measure | sum | | stok; bedelli üretim hesabı buna göre |
| description | Açıklama | M | text | — | | |
| mainFacilityEic | Ana Sayaç ID (OSB) | B | text | — | | az sayaçta dolu |

### Ekran 1 · usulsüzlük (`monthly_summary/irregularity`)

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan | Not |
|---|---|---|---|---|---|---|
| irregularityType | Usulsüzlük Tipi | B | text | — | | madde 28/7–8 |
| meterEic | EIC | B | text | dc | eic, meter_id (eic_to_meter_id) | |
| unauthorizedDetectionContractedPower | Kaçak Tespit Anı Sözleşme Gücü | Ö | power | sum | | oranlamada kullanılır |

(period, version, kurum, taxNo, groupNo üretimle aynı.)

### Ekran 1 · VKN/grup listesi (`monthly_summary/tax_groups`)

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan |
|---|---|---|---|---|---|
| facilityGroupDetailId | Tesis Grup Detay ID | B | number | — | |
| groupStatus | Grup Durumu | B | text | — | |
| isLastVersion | Son Versiyon | B | text | — | |

(period, version, taxNo, groupNo, kurum üretimle aynı.)

### Ekran 4 · Saatlik tüketim (`hourly_detail/consumption`)

Ekran 1 tüketimle aynı anlamdakiler aynı adı alır (kurum, VKN, Grup No,
perakende, tarife, SKTT, eic, sözleşme gücü, ana sayaç). Farklar:

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan |
|---|---|---|---|---|---|
| effectiveDate | Saat | Z | datetime | — | hour |
| withdrawal | Saatlik Tüketim | Ö | measure | sum | |
| _lum_parent_detail_id | Detay ID | B | number | — | detail_id |

Saatlik üretim (`hourly_detail/production`) dökümde yok (son çekim tüketim);
üretim tablosu ile aynı mantık, `supply` = Saatlik Üretim.

### Ekran 2 · Onaylı sayaç (`approved_meter`, `approved_meter_normalized`)

Analizde **normalize** tablo kullanılır (değerler sayı). Ham tablo yalnız kontrol
amaçlı.

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan | Not |
|---|---|---|---|---|---|---|
| organization.key | Perakende Şirket ID | B | text | dc | retail_company | |
| organization.value | Perakende Şirket | B | text | — | (etiket) | |
| meterReadingCompany.key | Sayaç Okuyan Kurum ID | B | text | dc | reading_company | |
| meterReadingCompany.value | Sayaç Okuyan Kurum | B | text | — | (etiket) | |
| readingType.key / .value | Okuma Tipi ID / Okuma Tipi | B | text | — | | üç zamanlı / saatlik |
| usageType.key / .value | Kullanım Tipi ID / Kullanım Tipi | B | text | — | | |
| city.key / .value | Şehir ID / Şehir | B | text | — | | |
| profileSubscription.key / .value | Profil Abone Grubu ID / Profil Abone Grubu | B | text | — | | |
| region | Bölge | B | text | — | | |
| meterName | Sayaç Adı | B | text | — | (meter_id etiketi) | |
| meterId | Sayaç ID | B | meter_id | dc | meter_id | |
| meterEic | EIC | B | text | dc | eic | |
| effectiveDate | Dönem (tarih) | Z | period | — | period_month | ayın başı; saat değil |
| effectiveDateStart | Geçerlilik Başlangıcı | Z | datetime | — | | perakende ay içi değişimi |
| effectiveDateEnd | Geçerlilik Bitişi | Z | datetime | — | | |
| version | Versiyon | B | text | — | | |
| supply | Veriş (kayıpsız) | Ö | measure | sum | | MWh |
| withdrawal | Çekiş (kayıpsız) | Ö | measure | sum | | |
| lossesSupply | Kayıplı Veriş (LÜM üretim) | Ö | measure | sum | | MWh; Ekran 1 `supply` (kWh) karşılığı |
| lossesWithdrawal | Kayıplı Çekiş (LÜM tüketim) | Ö | measure | sum | | MWh; Ekran 1 `withdrawal` (kWh) karşılığı |
| organizationConfiguration.* | (açıklama bekliyor) | M | text | — | | `?` |
| org_id, org_name, SAYAC OKUYAN KURUM ID/AD, Okuma Tipi, Sayac Kullanım Tipi(Key) | Türkçe kopyalar | T | | | | gizli (cevap 4) |
| original_row_count … *_diff, kontrol_durumu, normalize_kaynak | normalizasyon kontrol alanları | T / Ö | | | | veri kalitesi için açılabilir |

### Ekran 5 · Onaylı sayaç saatlik (`approved_meter_hourly_other/meter_hourly`)

| Ham sütun | Görünen ad | Rol | Anlamsal | Toplama | Ortak alan |
|---|---|---|---|---|---|
| effectiveDate | Saat | Z | datetime | — | hour |
| meterId | Sayaç ID | B | meter_id | dc | meter_id |
| meterEic | EIC | B | text | dc | eic |
| name | Sayaç Adı | B | text | — | (etiket) |
| supply / withdrawal | Saatlik Veriş / Çekiş (kayıpsız) | Ö | measure | sum | |
| lossesSupply / lossesWithdrawal | Saatlik Kayıplı Veriş / Çekiş | Ö | measure | sum | |

(Ham değerler metin; motor sayıya çevirir.)

### Ekran 6 · Üç zamanlı (`approved_meter_phase_hourly/meter_hourly`)

dayTime / peakTime / nightTime → Gündüz / Puant / Gece (Ö, measure, sum);
losses* → Kayıplı Gündüz / Puant / Gece; profileGroupMeterId → Profil Grup
Sayaç ID (B). Diğerleri Ekran 5 ve 2 ile aynı.

### Tüm tablolar · teknik alanlar

`_lum_source_id`, `_lum_run_id`, `_lum_extracted_at`, `_lum_dataset`,
`_lum_request_*`, `_lum_source_approved_run_id` → **T** (gizli).
`_lum_period` → Dönem (period_month), görünür.

## 5. Kullanıcı cevapları (17.12)

1. Ekran 2 `organization.key` = Ekran 1 `organizationId` (perakende) ve Ekran 2
   `meterReadingCompany.key` = Ekran 1 `meterReadingCompanyId`: **aynı kimlik**.
   → `retail_company` ve `reading_company` ortak alanları Ekran 2'ye de bağlanır.
2. **Birimler: Ekran 1 ve 4 (LÜM) kWh; Ekran 2 (ve saatlik kırılımı 5/6)
   MWh.** 1 ↔ 2 karşılaştırmasında 1 MWh = 1000 kWh dönüşümü gerekir; birim
   sözlükte tutulur, analiz motoru farklı birimli ölçüleri aynı hesapta
   kullanırken uyarır / dönüştürür (Faz 2).
3. **Versiyon = düzeltme dönemi.** Ör. sayaç 123, Mayıs 2026: Mayıs'ta 10 kWh
   (versiyon Mayıs 2026), Eylül'de 5 kWh'ye düzeltilmiş (versiyon Eylül
   2026). Sayaç okuyanlar 1 yıla kadar geriye dönük düzeltebilir. Çekimler
   varsayılan olarak **son versiyonu** alır; EPYS'te versiyon parametresiyle
   sorgulanabilir. → Aynı dönemin farklı tarihlerdeki çekimleri karşılaştırılarak
   **geriye dönük düzeltmeler** (miktar ve sıklık) izlenebilir: güçlü bir
   anomali/fraud göstergesi (ileri analiz planına).
4. Ekran 2'deki Türkçe kopya alanlar (`org_id`, `org_name`, `SAYAC OKUYAN
   KURUM ID/AD`, `Okuma Tipi`, `Sayac Kullanım Tipi(Key)`) EPYS alanlarının
   kopyası → **Teknik (gizli)**.
5. Açık: `organizationConfiguration.*` alanlarının anlamı (düşük öncelik).
