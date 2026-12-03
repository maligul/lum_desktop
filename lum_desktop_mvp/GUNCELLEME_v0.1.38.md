# LÜM v0.1.38 — Takılı çekimleri kapatma: tek adım

01.12.2026 · Kümülatif paket (v0.1.35–v0.1.38).

## Ne değişti
- Çöp Kutusu → **Takılı Çekimleri Bul**: tüm takılı çekimler onay kutularıyla
  (hepsi seçili) tek pencerede listelenir. **Seçilenleri Kapat** ile hepsi tek
  işlemde kapatılır; Run ID yazmak gerekmez.
- Güvenlik denetimleri aynı (işlem anında kilitler ve 24 saat kuralı yeniden
  kontrol edilir). Kalıcı silmedeki Run ID onayı korunur.
- Teşhis raporunda Çöp Kutusu satırı artık yeni yöntemi ölçer.

## Kurulum
ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.

## Doğrulama
1. `.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider` (offscreen ortam değişkeniyle).
2. Uygulamada Çöp Kutusu → Takılı Çekimleri Bul → 3 çekim listelenir →
   Seçilenleri Kapat. Beklenen: "3 çekim kapatıldı." mesajı.
3. Veri Yönetimi'nde kapatılan bir çekimi (ör. 1 dosyalık approved_meter
   2026-07) Çöp Kutusuna taşıyın ve süreyi not edin (beklenen: ~30 sn).
