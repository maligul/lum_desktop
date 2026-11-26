# LÜM Teşhis Paketi (v0.1.34-diag1)

Bu paket uygulama davranışını DEĞİŞTİRMEZ. Yalnızca ölçüm araçları ekler.
EPYS/CAS isteği yoktur, kullanıcı adı/parola sorulmaz, ortak klasöre yazılmaz.
Raporlar proje klasöründeki yerel `lum_health_reports/` klasörüne yazılır.

## İçerik
- `scripts/diagnose_lum_storage.py` — Ortak klasör sağlık ve okuma maliyeti ölçümü
  (manifest sayısı/boyutu, okuma süreleri, katalog soğuk/sıcak tarama, kilitler,
  okuma kilitleri, çöp kutusu, yerel staging artıkları, isteğe bağlı DuckDB).
- `scripts/watch_lum_ui.py` (v2) — Uygulamayı açar. Her ekran geçişinin,
  sayfa oluşturma/yenilemenin ve katalog okumalarının süresini ve ana
  thread'de mi çalıştığını kaydeder. Donmalarda stack izi alır.
- `tests/test_diagnose_lum_storage.py`, `tests/test_watch_lum_ui_timing.py`
- `.gitignore` — config.toml, .venv, release ve raporların repoya gitmesini engeller.

## Hipotez (ölçümle doğrulanacak)
1, 3, 4, 5, 6 ve Hata Kayıtları ekranlarının `reload()` / kaynak seçimi
işlemleri ana Qt thread'inde katalog okur. Önbellek 10 sn geçerlidir. Süre
dolunca bir ekran geçişi ortak klasördeki TÜM manifestleri (gösterilmeyen
başarısız çekimler dahil) yeniden okur. P2a yalnız 2. ekranı arka plana almıştı.
