# Teknik Mimari Kararları

## Katmanlar

1. `api/`: TGT, HTTP session, retry, sayfalama ve servis hata kontrolü.
2. `etl/`: Aylık özet, onaylı sayaç ve saatlik detay işlem hatları.
3. `storage/`: Snapshot kataloğu, DuckDB sorguları ve streaming Excel export.
4. `desktop/`: PySide6 ekranları; ETL veya dosya biçimi ayrıntılarını bilmez.

GUI ile çekme motoru aynı pakette olsa da birbirine doğrudan gömülü değildir.
İleride yalnız `desktop/` katmanı Streamlit/Power BI ile değiştirilebilir veya
ETL ayrı bir zamanlanmış EXE olarak çalıştırılabilir.

## Snapshot kararı

Özet ve sayaç yenilemelerinde overwrite yapılmaz. Bir çekim tamamlanana kadar
üst manifest `running` durumundadır ve görüntüleme kataloğuna girmez. Batch
Parquet dosyaları yazıldıktan sonra batch manifesti atomik olarak oluşturulur;
bu nedenle elektrik/ağ kesintisinde yarım dosya başarılı checkpoint sayılmaz.

Durumlar:

- `success`: bütün istekler tamamlandı.
- `partial`: kullanılabilir veri var fakat bazı istek/normalizasyon bölümleri hatalı.
- `failed`: akışı sürdürmeyi engelleyen temel hata oluştu.

GUI varsayılan olarak `success` ve `partial` çekimleri gösterir.

## Onaylı sayaç akışı

1. Son aylık özet çekiminden üretim için
   `meterReadingCompanyId + uniqueId`, tüketim için
   `meterReadingCompanyId + eic` alınır.
2. Yalnız `40Z` ile başlayan EIC'ler kabul edilir.
3. Notebook ile aynı kural uygulanır: `eic[4:-1].lstrip("0")`.
4. Aynı MRC + meterId tekrarları kaldırılır.
5. MRC içinde 10'lu meterId paketleri oluşturulur.
6. İstek `version=None`, `isLastVersion=True`, `isRetrospective=False`,
   `readStatus=True` ile yapılır.
7. Ham yanıt Parquet'e yazılır; her JSON alt objesi noktalı kolonlara açılır.
8. Full/partial normalizasyonu `meterId + version` bazında çalışır.

Normalizasyon bütün dönemi pandas'a tek parça yüklemez. DuckDB, meterId hash'ine
göre veriyi 32 parçaya böler. Aynı meterId her zaman aynı parçaya düştüğü için
grup hesabı korunur; yaklaşık RAM ihtiyacı datasetin 1/32'sine iner.

## Merge kararı

Ekran 3 seçilen özet çekimini seçilen sayaç çekimiyle şu anahtarda birleştirir:

```text
summary._lum_period = meter._lum_period
summary.meterId     = meter.meterId
```

Varsa `approved_meter_normalized`, yoksa ham `approved_meter` kullanılır.
LEFT JOIN sayesinde sayaçta karşılığı bulunmayan özet satırı kaybolmaz.
Çakışan kolon adlarını önlemek için tüm alanlar kaynak öneki alır.

## Büyük veri kararı

Qt tablosu yalnız seçili sayfadaki (varsayılan 500) satırı belleğe alır. Filtre
ve sıralama DuckDB SQL'e çevrilir. Excel export da `fetchmany(10_000)` ile akar;
tek DataFrame oluşturmaz. Saatlik export varsayılan üst sınırı 1.000.000 satırdır.

