# LÜM v0.1.45 — Ekran 4 hızı

14.12.2026 · Pencere başlığı: **LÜM Desktop v0.1.45**

## Neden
Ham yanıt testinde EPYS'in saatlik **tüketim** servisi, aynı 720 satır için
üretimden 11 kat yavaş çıktı (ortalama 2,4 sn, ara ara 12 sn+). Tüketimde
92.444 ID var. Paralel istek EPYS'i belirgin yavaşlatmıyor, iş hacmini
artırıyor. Sayfa boyutu 2000 en hızlısı.

## Ne değişti
1. **Uyarlamalı paralellik (Ekran 4):** Çekim `hourly_max_workers` ile başlar;
   saniyede tamamlanan istek sayısı arttıkça paralelliği 4'er artırır (en fazla
   `hourly_adaptive_max_workers`, varsayılan 30). Artış durursa geri çekilir;
   429 / 5xx / zaman aşımı görürse hemen düşürür. İlerleme satırında
   "paralel N, istek başına ort. X sn, Y kaynak/sn" yazar.
2. **Takılma kesici:** 30 sn'de yanıt vermeyen saatlik istek beklenmez; o ID
   çekimin sonunda normal zaman aşımıyla bir kez daha denenir. İlerlemede
   "… istek 30 sn içinde yanıt vermedi; yeniden deneniyor" görürsünüz.
3. **"Veri yok (EPYS)":** LUY-154 ve LUY-389 yanıtları hata sayılmaz, çekim
   bu yüzden `partial` olmaz, bir daha istenmez. Hatalar ekranında satırı
   kalır; `error_kind` sütunu `veri_yok` / `hata` ile filtrelenir.
4. **Sayfa boyutu:** `hourly_page_size` 1.000–10.000 dışındaysa uygulama
   açılırken uyarır.

## Kurulum
1. ZIP'i proje klasörünüzle birleştirin (v0.1.44.post1 üzerine).
2. Kendi `config.toml` dosyanızda `[etl]` altına (yoksa ekleyin):
```toml
hourly_max_workers = 20
hourly_adaptive_max_workers = 30
hourly_read_timeout_seconds = 30
```
   Eklemezseniz varsayılanlar: başlangıç sizin `hourly_max_workers` değeriniz,
   üst sınır 30, kısa zaman aşımı 30 sn.

## Doğrulama
1. Testler:
```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0145.txt
Remove-Item Env:QT_QPA_PLATFORM
```
2. Ekran 4 saatlik **tüketim** çekimi (yeni çekim), izleyiciyle, en az 20 dk:
```powershell
.\.venv\Scripts\python.exe scripts\watch_lum_ui.py --config config.toml --thread-dump-every 60
```
3. Ardından tanı raporu:
```powershell
.\.venv\Scripts\python.exe scripts\diagnose_fetch_stall.py --config config.toml --days 1
```
4. Paylaşın: pytest son satırı, rapor çıktısı, ilerleme satırından birkaç
   örnek ("paralel N, …"), en yeni `lum_etl_threads_*.txt`.

Karşılaştırma: 14.12 12:38 çekimi 10 paralel ile **6,8 ID/sn** idi.
