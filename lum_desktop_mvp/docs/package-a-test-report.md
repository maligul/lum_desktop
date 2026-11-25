# Paket A — Doğrulama özeti (2026-10-27)

**Kaynak baz:** v0.1.26.post1 (orijinal ZIP korunmuştur). Çalışma ayrı bir Git deposunda `feature/paket-a-temporal` dalında yapılmıştır; bu git geçmişi eski kullanıcı deposu geçmişi değildir.

**Uygulanan kapsam:** Merkezi Türkçe tarih sunumu; okunabilir Run ID listeleri / tam ID kopyalama; Türkçe QDateEdit ile seçilen yıl-aydan `YYYY-MM`; tablo görüntüsü ve Excel formatlı tarih değerleri.

**Korunan davranış:** ETL/API sorgu kodları, `RunCatalog` sıralaması, filtreleme/sıralama SQL'i, orijinal manifest/Parquet verisi, `run_id`, EIC türetimi, isLastVersion geri dönüşü, normalizasyon ve 10'lu sayaç sorgusu.

## Çalıştırılan testler

- `python -m pytest` seçilmiş 12 dosyalı senaryoda: **43 passed, 6 skipped**. Geçenler: zaman dilimi / tarih / etiket çakışması / Excel tür ve hücre biçimi / streaming iki sayfa / atomik hata temizliği / eski EIC / son versiyon payload / onaylı sayaç normalizasyonu / konfigürasyon / sürüm tutarlılığı.
- Tam test toplama başlangıç durumunda 16, son durumda 15 import hatası verdi: `PySide6`, `duckdb`, `pyarrow` mevcut çalışma ortamında kurulu değildi. Paket kurulum denemesi ağ/DNS hatası nedeniyle başarısız oldu.
- Qt/Parquet bağlantı testleri proje içindedir; eksik bağımlılık nedeniyle bu ortamda atlandı. Qt tablo modeli ve katalog etiketleyicisi ayrıca **sahte Qt/DuckDB arabirimleriyle** (gerçek bağımlılıkların yerine geçmeyen) mantık kontrolünden geçti.
- `python -m compileall -q src scripts tests`: başarılı.
- Paket kapsamı diff denetimi: ETL/API ve gerçek SQL sorgu motorunda değişiklik yok.

**Eksik doğrulama:** Windows üzerinde PySide6 6.10+, DuckDB ve PyArrow ile Qt takvim, gerçek Run seçicileri ve tam Parquet/Excel entegrasyon testleri çalıştırılmalı. Bunları geçilmiş gibi kabul etmeyin.

## Windows komutu

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_temporal_presentation.py tests\test_run_labels.py tests\test_management_calendar.py tests\test_meter_refresh_selection.py tests\test_table_temporal.py tests\test_export_temporal.py tests\test_version_metadata.py -q
Remove-Item Env:\QT_QPA_PLATFORM
```

Excel testleri için `openpyxl` geliştirme bağımlılığıdır; uygulamanın normal çalışması için gerekli değildir.
