# LÜM v0.1.44 — Düzeltme sürümü (plan)

Kanıt: 10.12 thread dökümleri (Ekran 1 detay aşamasında 22 örneğin 17'sinde
ana thread ortak alanda dosya kapatıyor, 18 istek thread'i boşta), UI stall
izleri (çekim + Excel aktarma sırasında 8–40 sn), tanı raporu (08.12'de
WinError 59 ile düşen çekim, eski özet çekimine bağlı saatlik çekimlerde
binlerce HTTP 400), kullanıcı raporu (Ekran 1 tür değişince eski satırlar).

1. Ekran 1 gösterimi — RED: tests/test_monthly_page_selection_qt.py
   (eski satır kalıyor; fabrika seçimi sabitlemiyor). GREEN: base.source_changed
   modeli boşaltır; current_selection/build_source_sql_from; shown_label.
2. CheckpointWriter (etl/checkpoint_writer.py) — sıralı tek yazıcı, sınırlı
   kuyruk, hata fetch döngüsüne taşınır; monthly + approved_meter; staging.
   retry_transient: commit_batch'teki tüm ortak alan işlemleri.
3. HTTP — CappedRetry (Retry-After üst sınırı, new() ile korunur),
   read_attempts, worst_case_request_seconds; on_idle "EPYS yanıtı bekleniyor".
4. Parquet yazıcı — ilk satır genişletilerek alan birleşimi (from_pylist ilk
   satıra bakıyor); metadata sabit sütun.
5. Tanı raporu v2 — correlationId ayıklama, sabitlenen özet çekimi, hız,
   sütun farkı.

Ertelenen (v0.1.45): çekimi ayrı sürece alma (GIL kaynaklı UI takılması,
Durdur'un asılı isteği kesmesi). Sonra analizde parçalı çalışma.
