# LÜM v0.1.44 — Düzeltme sürümü

10.12.2026 · Pencere başlığı: **LÜM Desktop v0.1.44**

Bu sürüm yeni özellik değil, 08–10.12 tanı çıktılarınızda görülen sorunların
düzeltmesidir. Analiz ekranı değişmedi.

## Ne düzeldi
1. **Ekran 1 "Tüketim seçtim, Üretim görünüyor":** Veri türü, dönem veya çekim
   değişince tablo hemen boşalır. Tablonun üstünde **Gösterilen: Tüketim
   özetleri · 2026-11 · <çekim>** satırı, tablodaki verinin hangi seçime ait
   olduğunu söyler. Seçim değişip henüz sorgulanmadıysa **Seçim: … — Sorgula'ya
   basın** yazar. Aynı düzeltme 4, birleşik (3) ve hata ekranlarında da var.
2. **Ekran 1 ve 2 çekimleri yazarken durmuyor:** Checkpoint'ler arka planda,
   önce yerel diske sonra ortak klasöre yazılır; istekler bu sırada devam eder.
3. **Ortak klasör ağ hatası (WinError 59 vb.):** Çekimi düşürmek yerine birkaç
   saniye arayla en fazla 4 kez yeniden dener.
4. **EPYS sessiz beklemeleri sınırlı:** Sunucu "sonra dene" derse en fazla
   60 sn beklenir; okuma zaman aşımı en fazla 2 deneme. Hiç yanıt gelmeyen
   dönemlerde ilerleme satırında "EPYS yanıtı bekleniyor; geçen süre" görünür.
5. **Parquet sütun kaybı:** Bir checkpoint'in ilk satırında boş gelen iç içe
   alanlar (ör. `xxx.ad`) o checkpoint'in tamamında düşüyordu; düzeldi.
   Önceki çekimlerde böyle bir kayıp olup olmadığını tanı raporundaki
   "sutun farki" satırları gösterir.

**Hâlâ açık (v0.1.45):** Arka planda çekim sürerken ekranın 8–40 sn takılması.
Nedeni Python'ın tek kilidi (GIL): çekim ve Excel aktarma aynı süreçte. Kalıcı
çözüm çekimi ayrı bir sürece almak; bir sonraki sürüm.

## Kurulum
1. ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin
   (üzerine yazın). ZIP, v0.1.41'den bu yana değişen tüm dosyaları içerir;
   v0.1.42/43'ü kurmuş olsanız da olmasanız da çalışır.
2. **Kendi `config.toml` dosyanızda** `[etl]` altında
   `hourly_max_workers = 10` yapmanızı öneririm (sizde 20). Yeni `[http]`
   ayarlarını eklemek zorunlu değil; eklemezseniz varsayılanlar geçerli.

## Doğrulama
1. Testler:
```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0144.txt
Remove-Item Env:QT_QPA_PLATFORM
```
2. **Ekran 1 kontrolü:** Ekran 1 → Üretim → Sorgula → Tüketim seçin (tablo
   boşalmalı) → Sorgula → üstteki "Gösterilen:" satırı Tüketim demeli. Dönem
   değiştirip geri gelin, tekrar deneyin.
3. **Tanı raporu (her sürümde):** Uygulamayı izleyiciyle açın, bir çekim
   başlatın (yarıda durdurmanız sorun değil, en az 10 dk çalışsın):
```powershell
.\.venv\Scripts\python.exe scripts\watch_lum_ui.py --config config.toml --thread-dump-every 60
```
   Uygulamayı kapattıktan sonra:
```powershell
.\.venv\Scripts\python.exe scripts\diagnose_fetch_stall.py --config config.toml --days 3
```
4. Paylaşın:
   - pytest özeti (son satır),
   - `diagnose_fetch_stall` çıktısı (ekrana basılan metin),
   - `lum_health_reports\lum_etl_threads_<tarih>.txt` (en yenisi),
   - `lum_health_reports\lum_ui_summary_<tarih>.txt` (en yenisi).

## Tanı raporu v2'de nelere bakacağız
- **sabitlenen kaynak … EN YENI DEGIL:** Saatlik çekim (ve devamı), detay
  ID'lerini başladığı andaki Ekran 1 çekiminden alır. Sonradan Ekran 1 yeniden
  çekildiyse eski ID'ler EPYS'te 400 alıyor olabilir. 08.12'deki 2.804 ve
  5.030 adet HTTP 400 bu yüzden mi, raporda servisin tam mesajı ile göreceğiz.
- **hiz:** kaynak/sn; v0.1.44 öncesi ile karşılaştıracağız.
- **en sik hatalar:** EPYS'in kendi hata mesajı artık kesilmeden görünür.

## v0.1.44.post1 (10.12 öğleden sonra)
- İzleyiciyle (`watch_lum_ui.py`) açıldığında seçim değişikliklerinin hiç
  uygulanmaması düzeltildi. 10.12 öğleden sonraki Ekran 1 kontrolü bu yüzden
  geçersizdi; lütfen tekrar deneyin (hem izleyiciyle hem normal açılışla).
- Tanı raporu sayfa boyutlarını ve `meterId` kaybı uyarısını gösterir.
