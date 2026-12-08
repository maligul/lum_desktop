# LÜM v0.1.41 — D1: Sütunları Düzenle

03.12.2026

## Ne değişti
- Her veri ekranında **Sütunları Düzenle** düğmesi: sütunları gizleyin,
  sıralayın, arayın. Tablo ve Excel bu düzeni kullanır.
- Düzen ekran + veri türü için hatırlanır; istediğiniz düzeni **Görünüm
  Olarak Kaydet** ile adlandırıp sonra tek tıkla uygulayabilirsiniz.
- Filtreler gizli sütunlarda da çalışır. Veriler, Parquet dosyaları ve ortak
  klasör değişmez; görünümler yalnız sizin bilgisayarınızda tutulur.
- Excel'de **ham sütun adları** seçeneği (sözlük adları yerine teknik adlar).

## Kurulum
ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.
Pencere başlığı **LÜM Desktop v0.1.41** olmalı.

## Doğrulama
1. Testler:
```powershell
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0141.txt
Remove-Item Env:QT_QPA_PLATFORM
```
2. Uygulamada 1. ekran → dönem/veri türü seçin → **Sütunları Düzenle** →
   birkaç sütunu kaldırın, birini **En Üste** alın → Tamam. Tablo yeni
   düzenle yenilenmeli; düğmede "N/M sütun" yazmalı.
3. Gizlediğiniz bir sütunda filtre uygulayıp Sorgula: filtre çalışmalı.
4. **Filtrelenen Veriyi Excel'e Aktar**: Excel aynı sütunları aynı sırayla
   içermeli. "Excel'de ham sütun adları" işaretliyken başlıklar teknik ad olmalı.
5. Başka ekrana geçip dönün, uygulamayı kapatıp açın: düzen hatırlanmalı.
   Veri türünü değiştirince (ör. Üretim → Tüketim) o türün kendi düzeni gelmeli.
6. Bir düzeni **Görünüm Olarak Kaydet** ile adlandırın, **Varsayılana Dön**,
   sonra kayıtlı görünümü seçip **Uygula**.
