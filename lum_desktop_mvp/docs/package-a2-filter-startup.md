# Paket A2 — Tarih filtresi, takvim ve başlangıç doğrulama

## Windows kullanım

1. Yeni ZIP'i ayrı dizine çıkarın. Kurumsal `config.toml`, `.venv` ve eski verileri yerinde koruyun.
2. `python -m pytest tests/test_localized_filter.py tests/test_localized_query_engine.py tests/test_filter_sql_integration.py tests/test_filter_suggestions_qt.py tests/test_period_selector_qt.py tests/test_lazy_page_source.py tests/test_catalog_snapshot_cache.py -q` çalıştırın (`python` için kendi `.venv\Scripts\python.exe` yolunu kullanın).
3. **Veri Yönetimi:** Tarih alanının ortasına tıklayın; takvim açılmalı. Seçili ay Türkçe görüntülenmeli. Gerçek EPYS isteğinde dönem yine `YYYY-MM` olmalıdır.
4. **Görüntüleme:** Dönem seçimi Türkçe ay adıyla görünmeli. Eylül 2026 seçildiğinde kaynak dosyası 2026-09 kalmalıdır.
5. **Filtre:** `effectiveDate`, `period`, `version` gibi alanlarda `01.10.2026` veya `01.10.2026 - 13.20` girin. Önceden desteklenen ham ISO metinlerle filtre çalışmaya devam etmelidir.
6. **Değerleri Listele:** Sütun seçin, düğmeye tıklayın; listede arayın, öğeyi çift tıklayın. Filtre eklenince görünen değer Türkçe, sorgu değeri ise kaynak biçiminde olmalıdır. Sonuçlar 100 ile sınırlıdır; daha fazlası için arama yazın.
7. **Açılış:** Uygulama açılışı ve ilk ekran değiştirmesi sürelerini önceki sürümle aynı makinede karşılaştırın. İlk açılışta tüm ekranların manifestleri okunmaz; ilk defa açılan ekranda ilk sorgu gecikmesi yaşanabilir.

## Güvenlik ve sınırlamalar

- Veri kaynakları, Run ID ve ETL verileri değiştirilmez.
- `Değerleri Listele` yalnızca kullanıcı tetiklediğinde SQL DISTINCT çalıştırır; çok büyük Parquet dosyalarında arama biraz sürebilir.
- GUI kataloğu 10 saniye kadar eski liste gösterebilir; uygulamadan yeni çekim tamamlandığı bildirildiğinde yenilenir.
- Bu paket geliştirilirken konteynerde `PySide6`, `duckdb` ve `pyarrow` bulunmadığı için tam UI/Parquet entegrasyonu burada doğrulanamadı. Windows `.venv` testleri zorunludur.

## Ay filtresi örnekleri

- `_lum_period` tabloda `Ekim 2026` görünür; kaynak satırda `2026-10` olarak kalır.
- `_lum_period` için `Eşittir` + `Ekim 2026` veya `İçerir` + `Ekim` kullanılabilir.
- Saat içeren sütun için `01.10.2026 - 13.20` görünen dakika düzeyinde eşleşir.
- Değer listesi araması yalnız kullanıcı düğmeye bastığında çalışır.
- Veri Yönetimi'nin yarım kalan çekim kontrolleri önbelleksizdir.

Windows PowerShell'de UI testleri için:

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_localized_filter.py tests\test_localized_query_engine.py tests\test_filter_sql_integration.py tests\test_filter_suggestions_qt.py tests\test_period_selector_qt.py tests\test_lazy_page_source.py tests\test_catalog_snapshot_cache.py tests\test_table_temporal.py -q
```
