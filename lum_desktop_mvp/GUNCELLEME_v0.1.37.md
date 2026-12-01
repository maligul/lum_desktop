# LÜM v0.1.37 — P3: Çöp Kutusu performansı + takılı çekimler

26.11.2026 · Kümülatif paket (v0.1.35 + v0.1.36 + v0.1.37).

## Ne değişti
- Çöp Kutusuna taşıma ve kalıcı silme öncesi sahiplik denetimi klasör
  listelemesiyle yapılır. Ölçülen 470 sn'lik denetimin birkaç saniyeye inmesi
  beklenir (yerel modelde 475 sn → 6,4 sn).
- Güvenlik kuralları aynı; başka bir çekimin klasöründe gizli bir bağlantı
  varsa artık o da yakalanır.
- Çöp Kutusu ekranında **Takılı Çekimleri Bul**: uygulama kapandığı için
  "çalışıyor" durumunda kalmış çekimleri bulur ve onayınızla "başarısız"
  olarak kapatır. Veri dosyalarına dokunmaz.

## Kurulum
1. Uygulamayı kapatın; proje klasörünü yedekleyin.
2. ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.
3. v0.1.35 temizlik adımlarını yapmadıysanız: `GUNCELLEME_v0.1.35.md`.

## Windows doğrulaması

1. Testler:
```powershell
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0137.txt
Remove-Item Env:QT_QPA_PLATFORM
```

2. Aynı salt okunur prova (önce/sonra karşılaştırması; kimse Çöp Kutusu işlemi yapmıyorken):
```powershell
.\.venv\Scripts\python.exe scripts\diagnose_lum_storage.py --config config.toml --trash
```
Not: provadaki "referans kontrolu" satırı eski yöntemin örnek ölçümüdür ve
yine ~500 sn tahmin gösterir; karşılaştırılacak değer **envanter provasi**
`elapsed_s` (önce 470,2 sn).

3. Takılı çekimler (uygulamada): Çöp Kutusu → **Takılı Çekimleri Bul**.
Beklenen: 3 çekim listelenir (2 × hourly_detail 2026-08, 1 × approved_meter
2026-07). İsterseniz birini seçip Run ID'yi yazarak kapatın; ardından
Veri Yönetimi'nden Çöp Kutusuna taşıyıp süreyi not edin.
