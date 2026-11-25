# v0.1.26 — EIC meterId ve son versiyon kurtarma

## 1. Üçüncü ekranın boş sayaç kimlikleri

`MergedPage.build_source_sql()` LÜM Özet Parquet'inden okuduğu üretim/tüketim
satırlarında `meterId` değerini orijinal veri üzerinde değiştirmeden sanal
SQL görünümünde tamamlar. Kaynak `meterId` doluysa korunur. Boşsa,
konfigüre edilen EIC sütunundan başlayarak mevcut `uniqueId`, `eic`,
`etsoCode`, `uniqueId/eic` sütunları denenir.

Geçerli dönüşüm örnekleri:

| EIC | Türetilen meterId |
| --- | ---: |
| `40Z0000560383281` | `56038328` |
| `40Z000001823999E` | `1823999` |
| `40Z0002001887103` | `200188710` |

Yalnızca `40Z` ile başlayan, beşinci karakterden son kontrol karakterinin
öncesine kadar **tamamen rakamlardan oluşan** orta bölüm kabul edilir;
sol sıfırlar atılır. Bilinmeyen/bozuk kodlar birleştirilmez. Bu SQL
projeksiyonu `summary__meterId` alanını ekranda da doldurur.

E0 `scripts/diagnose_merge.py`, ekranla aynı sanal dönüşümü kullanır.
Önceki sürümlerin E0 istatistikleri yeni sürümle karşılaştırılırken
bu kural değişikliğini dikkate alın. Ham Parquet, kullanıcı dosyaları ve
manifestler değiştirilmez. **LÜM Özet'i yeniden çekmek gerekmez.**

## 2. Servis boş dönerse `isLastVersion` kurtarma

Aynı onaylı sayaç list endpoint'i, dönem/okuma şirketi/meterId ve diğer
filtreleri koruyarak aşağıdaki sırada sorgulanır:

1. 10'lu normal `meterIds` sorgusu `isLastVersion: true`.
2. Toplu istek hata aldıysa veya bazı ID'ler yoksa, etkilenen ID'ler
   `meterIds: [id]` / `isLastVersion: true` ile sorgulanır.
3. Hâlâ **başarılı ama boş** gelen ID için bir kez
   `meterIds: [id]` / `isLastVersion: null` sorgulanır.
4. Dönüş `version` alanları tarih/saat/saat dilimine göre karşılaştırılır;
   yalnızca en yeni sürümün satırları saklanır. Aynı sürümdeki çoklu
   zaman aralıkları da saklanır ve eski `normalize_approved_meter_frame`
   kurallarıyla işlenir.
5. Belirsiz/geçersiz sürüm, hata veya yok sayılmış meterId sessizce
   başarılı sayılmaz; hataya yazılır. Her ID'nin sonucu RunStore
   manifestindeki `approved_meter` outcome'larına yansır.

`isLastVersion` boş değeri bu sürümde **JSON `null`** biçimindedir.
Bu biçimin canlı servis tarafından kabul edildiğini kurum ağında
kontrol etmek gerekir; henüz canlı EPYS çağrısı yapılmadı.

### Çekim ve kontrol

- Yeni ZIP içindeki dosyaları uygun klasöre açıp kendi `config.toml`
  ve `.venv` ortamını koruyun.
- Windows'ta yukarıdaki README testlerini çalıştırın; testi geçmeyen
  sürümle veri çekimi başlatmayın.
- Yeni sürümü açıp Eylül 2026 için **Onaylı Sayaç / Tam yenileme**
  yapın. Eski `empty` sonuçlar tamamlanmış sayıldığı için geçmiş run'a
  `Eksik/hatalıları tamamla` uygulanması bu yeni kuralla aynı sonuç değildir.
- Çekim ilerlemesinde `isLastVersion=null denemesi` sayısını görün;
  servis hataları için Hatalar ekranını kontrol edin.
- Üretim karşılaştırmasında eski LÜM Özet Run ID + **yeni** Onaylı Sayaç
  Run ID'yi seçip eksik `summary__meterId` değerlerini kontrol edin.
- E0 raporunu yeniden çalıştırarak Eylül 2026 için kalan eşleşmeyenleri
  inceleyin. `summary.json` ve maskelenmiş `examples.csv` dosyalarını
  paylaşmak yeterlidir; tam kimlik içeren Parquet paylaşımı gerekli değil.

### Veri güvenliği ve uygulama sınırı

- Orijinal veri kaynağı değişmez; SQL sanal türetim/yeniden sorgulama
  farklı işlemlerdir.
- `isLastVersion: null` yanıtı birden fazla sürüm döndürebilir;
  bu sürüm en yeni `version`'a ait *bütün* satırları korur. En yeni sürüm
  yalnızca kısmi tarih aralığını kapsıyorsa eski aralıklardan tutar
  eklenmez; normalize görünümün `kontrol_durumu` bilgisine bakılmalıdır.
- Yeni sorgu davranışının canlı EPYS sunucusunda doğrulanması, verilen
  verilerin 6500 ETSo örneğine nasıl dağıldığının analizinden ayrıdır.
