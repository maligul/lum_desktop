# LÜM v0.1.43 — Her tablo her tabloyla, eşleşme denetimi, ortak klasöre yayın

08.12.2026 · Pencere başlığı: **LÜM Desktop v0.1.43**

## Analiz ekranındaki yeni akış
Sekmeler: **1 Tablolar → 2 Birleştirme → 3 Hesaplanan Sütunlar → 4 Satır
Filtresi → 5 Özet / Pivot**.

1. **Tablolar** — *Ekle…* ile her tabloya kısa bir ad verin (Özet, Sayaç,
   Ekim…), kaynağı ve dönem(ler)i seçin. Aynı kaynağı farklı dönemlerle iki
   kez ekleyebilirsiniz (aylık karşılaştırma). İlk tablo sol taraftır.
2. **Birleştirme** — *Ekle…* ile sıradaki tabloyu mevcut sonuca bağlayın:
   - Tür: *Eşleşenler* · *Soldakilerin tümü + eşleşen* · *İki tarafın tümü* ·
     *Yalnız eşleşmeyen (sol)* (ör. özette olup sayaçta olmayanlar) · *Alt alta ekle*
   - Anahtarlar: sol sütun = sağ sütun, her biri için **eşitleme**: Sayı
     (`meterId` metin/sayı farkı), Metin (boşluk ve büyük/küçük harf), Saat/Gün/Ay
     (`+03:00` ve `Z` biçimleri İstanbul saatine çevrilir). Pencere kural önerir.
3. Sütunlar tablo adıyla gelir: `[Özet.meterId]`, `[Sayaç.supply]`; formül,
   filtre ve özet bunlarla çalışır.

**Eşleşme denetimi:** Çalıştır'da önce her birleştirme sayılır: iki tarafın
satırları, eşleşen/eşleşmeyen, tekrar eden anahtar. Tekrar eden anahtar
satırları çoğaltacaksa (toplamlar şişer) uygulama durur, sayıları gösterir ve
onay ister. Onay analize kaydedilir. *Eşleşme Raporu* son denetimi gösterir.

**Hazır…** — 1+2 Üretim / Tüketim (meterId) ve 4+5 Saatlik Tüketim (EIC +
saat) tarifleri. Kaynakların ortak en yeni dönemiyle yüklenir; düzenleyip
kendi adınızla kaydedebilirsiniz. 4+5 anahtarları sütun dökümünüze göre
kuruldu; gerçek veride doğruluğunu Eşleşme Raporu gösterir.

**Ortak Klasöre Yayınla…** — sonuç (tablo filtreleri + görünür sütunlar)
ortak klasörde `yayin\<Konu>\<Ad>.csv` (veya `.parquet`) olarak, yanında
analiz tanımını içeren `<Ad>.json` ile yazılır.
- *Sabit adla güncelle*: aynı dosyanın üzerine yazar; Oracle DV veri kümesini
  yenilediğinizde yeni sonucu görür.
- *Tarihli yeni kopya*: `<Ad>_YYYYMMDD_HHMM`.
- CSV: UTF-8, virgülle ayrılmış, ondalık nokta, ilk satır başlık.

### Oracle DV önerisi
- Önce CSV ile deneyin (kesin desteklenir). Parquet desteği DV sürümüne bağlı;
  küçük bir dosyayla deneyin.
- DV'ye **özet** sonuçları yayınlayın (sayaç × gün, kurum × saat…). Saatlik
  ham veri (ayda on milyonlarca satır) dosya yükleme için çok büyüktür.

## Kurulum
ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.

## Doğrulama
1. Testler:
```powershell
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0143.txt
Remove-Item Env:QT_QPA_PLATFORM
```
2. **Hazır… → 1+2 Özet Üretim ⟷ Onaylı Sayaç** → Çalıştır. Onay sorarsa
   sayıları not edin; *Eşleşme Raporu* metnini paylaşın.
3. **Hazır… → 4+5 Saatlik Tüketim** → Çalıştır (uzun sürebilir; İptal
   kullanılabilir). Süreyi ve Eşleşme Raporu'nu paylaşın — anahtarların doğru
   olup olmadığını bu söyleyecek.
4. Bir özet sonucu **Ortak Klasöre Yayınla…** (CSV, sabit ad) → DV'de
   dosyayı veri kümesi olarak yüklemeyi deneyin.
