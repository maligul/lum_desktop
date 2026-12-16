# LÜM v0.1.46 — Veri Modeli ekranı

17.12.2026 · Pencere başlığı: **LÜM Desktop v0.1.46** · BI tasarımının 1. aşaması

## Kurulum

1. ZIP'i proje klasörünüzle birleştirin (son push'unuzun, "post 1 sürüm", üzerine).
2. Eski sözlük ekranının dosyalarını silin (ZIP dosya silemez):
```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
Remove-Item src\lum_app\desktop\screens\column_dictionary.py, tests\test_column_dictionary_page_qt.py -ErrorAction SilentlyContinue
```
3. Testler:
```powershell
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0146.txt
Remove-Item Env:QT_QPA_PLATFORM
```
4. Config değişikliği yok.

**Ekip:** Sözlük dosyası eski sürümlerle uyumlu; eski EXE'ler okumaya devam eder.
Ancak düzenlemeyi **yalnız v0.1.46'dan** yapın: eski sürümden bir sütun
düzenlenirse o sütunun rol/ortak alan/açıklama bilgisi düşer.

## Veri Modeli nasıl kullanılır

Menüde **Veri Modeli** (eski "Sütun Sözlüğü"nün yerinde).

### 1. Tablo seçin
Solda ekranlara göre tablolar var (Ekran 1 · Aylık Üretim, Ekran 2 · Onaylı
Sayaç (normalize), Ekran 4 · Saatlik Tüketim …). Bir tabloya tıklayınca son
çekimdeki **tüm sütunları** ızgarada görürsünüz.

### 2. Izgarayı okuyun
| Sütun | Anlamı |
|---|---|
| Ham sütun / Tip | EPYS'ten gelen ad ve veri tipi (değişmez) |
| Durum | **öneri** (gri italik, henüz kaydedilmedi) · **kayıtlı** · **değişti** (kaydedilmeyi bekliyor) · **kaldırılacak** · **—** (tanım yok) |
| Görünen ad | Ekranlarda ve dışa aktarmada görünecek başlık |
| Rol | Boyut (kırılım) · Ölçü (toplanır) · Zaman · Metin/Not · Teknik (gizli) |
| Anlamsal tür / Toplama / Birim | Sütunun anlamı, analizde varsayılan özet yöntemi, birim (kWh / MWh) |
| Ortak alan | Tablolar arası eşleşme bağı (aşağıda) |
| Açıklama | Not; örn. "Stok: dönemler arası toplanmaz" |

### 3. Önerileri kabul edin (ilk iş)
1. Bir tablo seçin, öneri satırlarına göz atın.
2. Yanlış gördüğünüzü hücreden düzeltin (ad/birim/açıklama yazarak; rol,
   anlamsal tür, toplama açılır listeden).
3. **Önerileri kabul et**: satır seçmediyseniz tablodaki tüm öneriler,
   seçtiyseniz yalnız seçilenler "değişti" olur.
4. Başka tablolara geçip aynısını yapın — değişiklikler tablo değiştirince
   kaybolmaz; **Kaydet (N)** düğmesi toplam sayıyı gösterir.
5. **Kaydet**: hepsi tek seferde ortak klasöre yazılır, herkes görür.

Önerim: önce Ekran 1 (Aylık Üretim, Aylık Tüketim, VKN/Grup Listesi), sonra
Ekran 2 (normalize), Ekran 4 (Saatlik Tüketim) ve Ekran 5.

### 4. Ortak alan bağları
**Ortak alan** hücresine çift tıklayın:
- **Bağ ekle** → ortak alanı seçin (ör. "Tesis grubu (facility_group)").
- Bileşik alanlarda **parça**: VKN sütunu parça 0, Grup No sütunu parça 1.
- **Kural** genelde boş bırakılır (ortak alanın kendi kuralı). EIC'den sayaç
  ID'si türetmek için `EIC → Sayaç ID` seçilir (Ekran 4'te hazır gelir).
- "Bu sütun şu ortak alanın etiketi": kimlik değil **ad** sütunları için
  (ör. `meterReadingCompany` → Sayaç okuyan kurum). Eşleşme kimlikle,
  gösterim adla yapılır.

Kural: bir tabloda bir ortak alan parçası **tek** sütuna bağlanır. Grup No'yu
tek başına ortak alan yapmayın; o Tesis grubunun 2. parçasıdır.

### 5. Ortak alanlar listesi
Soldaki **★ Ortak alanlar**: tüm ortak alanlar, parçaları/kuralları ve kaç
tabloda bağlı oldukları. **Ekle…** ile yeni alan (ör. şehir), **Düzenle…**,
**Sil**. Silinen alanın bağları sözlükte kalır ama eşleştirmede kullanılmaz.

### 6. Eşleşme kontrolü
Altta **Eşleşme kontrolü…**:
- **İki tablo:** ortak alan + sol/sağ tablo + dönem → farklı değer sayıları,
  eşleşen, yalnız solda/sağda ve örnekler. Örnekler:
  - Sayaç: Ekran 1 Aylık Tüketim ↔ Ekran 2 normalize
  - Tesis grubu: Ekran 1 Aylık Üretim ↔ Aylık Tüketim (karşılığı olmayan grup var mı?)
  - EIC: Ekran 4 Saatlik Tüketim ↔ Ekran 5 Onaylı Sayaç Saatlik
- **Aynı tablo kural doğrulama:** Ekran 1 Aylık Tüketim, sol `eic` +
  `EIC → Sayaç ID`, sağ `meterId` + `Sayaç kimliği` → EIC kuralı kaç satırda
  meterId ile aynı?

Kontrol önce ortak alanların ilgili tablolarda **kayıtlı** olmasını ister
(önce Kaydet). Büyük saatlik tablolarda birkaç dakika sürebilir; arayüz donmaz.

### 7. Geçmiş
Bir satır seçip **Geçmiş…** → o sütunun tüm değişiklikleri; **Seçili
değişikliği geri al** yeni bir revizyon olarak eski hale döndürür.

## Bu sürümde olmayanlar (sonraki aşamalar)
- Yeni Analiz ekranı (alan listesi, raflar, otomatik birleştirme): v0.1.47.
  O zamana kadar mevcut analiz ekranı aynen çalışır.
- Grafik ve kayıtlı raporlar: v0.1.48. Veri hazırlama (ML): v0.1.49.

## Tanı (her sürümde)
Önerileri kaydettikten sonra:
```powershell
.\.venv\Scripts\python.exe scripts\diagnose_data_model.py --config config.toml
```
Çıktıyı paylaşın: tablo başına kayıtlı tanım sayısı, ortak alan kullanımı ve
**Sorunlar** (eksik bileşik parça, aynı parçanın iki sütuna bağlanması,
bilinmeyen ortak alan). Ayrıca birkaç **Eşleşme kontrolü** sonucunu
(özellikle EIC → Sayaç ID doğrulaması ve Ekran 4 ↔ 5 EIC) gönderin; 4+5
eşleşmesinin gerçek veride doğruluğu buradan çıkacak.
