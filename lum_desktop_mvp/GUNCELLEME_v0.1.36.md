# LÜM v0.1.36 — P2b: Filtre değer araması

26.11.2026 · v0.1.35'in üzerine kurulur (bu paket v0.1.35 değişikliklerini de içerir).

## Ne değişti
- "Değerleri Listele" penceresi açılırken arayüz hiç beklemez; okuma kilidi ve
  arama işçide çalışır.
- Arama sürerken geçen süre gösterilir ve **İptal** düğmesi etkindir. Pencereyi
  kapatmak, yeni arama yapmak veya ekranda başka çekim/veri türü seçmek de
  süren aramayı durdurur.
- Eski bir aramanın geç gelen sonucu yeni aramanın listesini bozmaz.
- Uygulama açılışı yeniden hızlandı; açılışta yinelenen katalog taraması yok.
- Arama sonuçları, sıralama ve 100 değer sınırı aynı. EPYS, Parquet, manifest,
  Çöp Kutusu ve kilit kuralları değişmedi.

## Kurulum
1. Uygulamayı kapatın; proje klasörünü yedekleyin.
2. ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.
3. v0.1.35 talimatındaki dosya silme ve `git rm --cached` adımlarını henüz
   yapmadıysanız yapın (`GUNCELLEME_v0.1.35.md`).

## Windows doğrulaması

```powershell
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0136.txt
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe scripts\watch_lum_ui.py --config config.toml --stall-seconds 1
```

Arayüzde (veri çekimi başlatmadan):
1. 2. Onaylı Sayaç → en büyük dönem → Ham servis kayıtları; filtre alanları
   hazır olunca sütun olarak "Okuma Tipi"ni seçip **Değerleri Listele**.
2. Pencere açıkken süre sayacının ilerlediğini görün; sonuç gelince listeyi kontrol edin.
3. Aynı pencerede bir arama yazıp **Ara**, hemen ardından **İptal**.
   "Arama iptal edildi." yazmalı; pencere kapatılabilir olmalı.
4. Yeniden arayın ve sonuç gelmeden pencereyi kapatın; sonra 1. ekranda
   meterId benzeri büyük bir sütunda aynı adımları tekrarlayın.
5. Pencereyi kapatın.

Kabul ölçütü: `lum_ui_summary_*.txt` içinde "Donmalar" bölümü boş (1 sn eşik);
ekran geçişleri 200 ms altında; açılıştaki ilk geçiş (data_management) 100 ms civarı.
