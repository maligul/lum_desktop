# Paket A — Tarih, çekim etiketi ve takvim doğrulaması

Sürüm: **0.1.27** (v0.1.26.post1 üzerine)

## Değişen kullanıcı deneyimi

- Veri Yönetimi dönem seçimi artık Türkçe takvimlidir; ekranda `01.09.2026` görünse bile ETL ve EPYS'ye `2026-09` aktarılır. Ay içindeki herhangi bir gün aynı dönemi seçer.
- Çekim seçimleri `24.09.2026 - 14.09 — Tamamlandı` biçimindedir. Aynı dakikada iki çekim varsa görünen etiket kısa teknik ek içerir: `24.09.2026 - 14.09 · e2d4128c — Tamamlandı`. Öğeye sağ tıklayıp **Tam Run ID kopyala** ile `r-20260924T140930-e2d4128c` gibi özgün kimliği alabilirsiniz; her öğenin ipucu da teknik kimliktir.
- Tablo görünümünde tarih `gg.aa.yyyy`, saat içeren tarih `gg.aa.yyyy - ss.dd` gösterilir. Hücre üzerine gelince özgün ISO zamanı, kullanıcı verisi rolünde özgün Python değeri korunur. Sorgulama/sıralama ve SQL filtreleri hâlâ özgün kolon adını/veri tipini kullanır.
- Excel aktarımında tarih sütunları Excel'in gerçek tarih/saat hücresi ve biçimiyle yazılır. Dönem kodu `2026-09`, sayaç kimliği ve sayısal miktarlar değiştirilmez. Tarihçe görünümü *sadece sunum dönüşümüdür*.

## Windows üzerinde önerilen doğrulama

1. Kaynak ZIP'i **ayrı bir dizine** açın. Mevcut `config.toml` ve `.venv` dosyalarınızı koruyun. Canlı EPYS testi için yeni veri çekimine gerek yoktur.
2. Mevcut sanal ortamda şunları çalıştırın:

```powershell
$env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_temporal_presentation.py tests\test_run_labels.py tests\test_management_calendar.py tests\test_meter_refresh_selection.py tests\test_table_temporal.py tests\test_export_temporal.py tests\test_version_metadata.py -q
Remove-Item Env:\QT_QPA_PLATFORM
```

3. Uygulamayı açın. Veri Yönetimi ekranındaki takvimi **01.09.2026** ve **28.09.2026** yapıp 2026-09 döneminin kullanılacağını kontrol edin; test amacıyla gerçek EPYS çekimi başlatmanız gerekmez.
4. 1, 2, 3, 4, 5, 6 ve Hatalar ekranlarında çekim tarihlerini, aynı dakikadaki etiket ayırıcısını ve sağ tıkla teknik kimlik kopyalamayı inceleyin.
5. 2. ekran → `Onaylı Sayaç` → `Normalize kayıtlar`: tarihli kolonları ve `Filtrelenen Veriyi Excel'e Aktar` çıktısındaki tarih/saat hücrelerini karşılaştırın.

**Sınır:** Bu sürüm mevcut Parquet, manifest, Run ID, istek URL'leri, servis payload'ları, 10'lu sayaç kurtarma ve versiyon/normalizasyon hesaplarını yeniden yazmaz. Yalnızca UI ve Excel gösterimi değişir. Olası biçim çelişkisinde tablodaki hücrenin araç ipucunda özgün kaynak değerini kontrol edin.
