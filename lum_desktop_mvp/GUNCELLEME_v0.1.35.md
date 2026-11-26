# LÜM v0.1.35 — Ekran geçişlerinde donma giderildi + bakım

25.11.2026

## Ne değişti
- Ekran geçişlerinde ortak klasöre erişilmez. Çekim listeleri bellekten gelir.
  Tek bir arka plan thread'i listeyi yeniler ve yalnızca değişen manifestleri
  okur. Pencere ilk açıldığında liste arka planda yüklenir (alt durum
  çubuğunda "Çekim listesi arka planda yükleniyor…").
- 1/3/4 ekranlarında yenilemede seçili çekim/görünüm korunur.
- E0 teşhis komutu, ortak kök yoksa artık klasör oluşturmaz.
- Eskimiş 3 test güncellendi; `diagnose_lum_storage.py` teşhis scripti.
- EPYS istekleri, Parquet/manifest dosyaları, Çöp Kutusu ve kilit kuralları
  DEĞİŞMEDİ.

## Bilinen ve bu sürümde ele alınmayan
- Filtredeki "Değerleri Ara" hâlâ ana thread'de okuma kilidi + Parquet
  şeması açıyor (ölçülen şema açılışı 1,5–2,2 sn). P2b kapsamında.
- Bir sorgunun ilk açılışı (40–50 küçük Parquet dosyası) 1,5–4 sn sürebilir;
  işçi thread'indedir, pencereyi dondurmaz. Küçük dosya sayısı ayrı iş.

## Kurulum
1. Uygulamayı kapatın; proje klasörünü yedekleyin.
2. ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.
3. `config.toml` ve `.venv` korunur. Ek paket gerekmiyor; atlanan Excel
   testleri için isteğe bağlı: `.\.venv\Scripts\python.exe -m pip install openpyxl`

## Windows doğrulaması (proje klasöründe)

```powershell
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0135.txt
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe scripts\watch_lum_ui.py --config config.toml --stall-seconds 2
```

Beklenen pytest: tüm testler geçer; yalnız büyük veri testi ve (orijinal
v0.1.33 scripti geri yüklenmediyse) `test_diagnose_cli_readonly` atlanır.

`watch_lum_ui` ile önceki turu tekrarlayın: ekranları sırayla gezin, 15 sn
bekleyin, turu tekrarlayın, 1. ekranda dönem değiştirip Sorgula'ya basın,
pencereyi kapatın. Kabul ölçütü: `lum_ui_summary_*.txt` içinde hiçbir ekran
geçişi 200 ms'yi aşmaz ve "Donmalar" bölümü boştur.
