# LÜM v0.1.45 — Ekran 4 hızı (plan)

Kanıt: 14.12 çekim dökümü (%91 EPYS yanıtı bekleme), ham yanıt testi
(tüketim 11x yavaş, tail 12 sn), sayfa testi (2000 en iyi; 15'te 205 sn),
eşzamanlılık (5 paralelde ort. +%13, iş hacmi x4,4).

1. AdaptiveConcurrency (etl/concurrency.py) — pencere başına iş hacmi ile tepe
   arama, throttle'da %30 kesme; bounded_parallel_map(limiter=...) gönderilen
   iş = paralellik. TDD: tests/test_adaptive_concurrency.py.
2. outcomes.py — COMPLETED_STATUSES (+not_found), classify_error (tüm kodlar
   listede ise), error_kind; run_store/catalog tamamlanmış kümeleri.
3. Takılma kesici — ApiClient.read_timeout (thread-local), hourly kısa
   zaman aşımı + sonda tek yeniden deneme. TDD: tests/test_hourly_v0145.py.
4. Config — hourly_adaptive_max_workers, hourly_read_timeout_seconds,
   not_found_error_codes, hourly_page_size 1.000–10.000 doğrulaması.
5. Tanı raporu v3; hız testi v2 (sayfa modu, iş hacmi yorumu).

Ertelenen: v0.1.46 çekimi ayrı sürece alma.
