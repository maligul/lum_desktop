# v0.1.25 — 2. ekran Onaylı Sayaç normalizasyon görünümü

## Ekranlar neden farklı görünüyordu?

`2. Onaylı Sayaç Verileri` ekranında iki ayrı kalıcı Parquet veri seti vardı:

- `approved_meter`: EPYS yanıtında gelen **ham** sayaç aralıkları ve versiyonlar
- `approved_meter_normalized`: çekim sırasında oluşturulan **normalize** sayaç/dönem satırları

v0.1.24'te 2. ekranın varsayılan seçeneği ham veri, 3. ekranın
(`Özet + Onaylı Sayaç`) tercihi ise varsa normalize veriydi. 2. ekrandan
Excel'e aktarma o ekranda seçilen **ham** kaynakla yapıldığı için, tam dönem
ve parçalı aralıklar ayrı satırlarda görünüyordu.

v0.1.25'te 2. ekran da varsayılan olarak normalize görünümü seçiyor. Görünüm
listesi açıkça iki seçenek gösteriyor ve Excel, Sorgula ile **aynı**
seçili kaynağı kullanıyor. Ham kayıtlar inceleme için isteğe bağlıdır.
Normalize veri seti oluşmamış run'larda uygulama sessizce normalizasyon
taklidi yapmaz; yalnız mevcut ham veriyi gösterdiğini açıkça belirtir.

**Önemli:** `Tüm çekimler (geçmiş dâhil)` görünümünde her çekimin normalize
satırları ayrıca bulunur; aynı sayaç farklı run'larda tekrar edebilir. Çoklu
run toplamları tekil aylık toplam olarak yorumlanmamalıdır. Tekil çekim seçin.

## Örnek: 2026-08

Aynı sayaçta bu satırlar ham veri setinde korunur:

| Aralık | supply | withdrawal |
|---|---:|---:|
| 30–31 Ağustos | 0 | 155,05938 |
| 01–29 Ağustos | 0,27846 | 1633,52133 |
| 01–31 Ağustos | 0,27846 | 1788,58071 |

v0.1.24 normalizasyon fonksiyonu bu örneği **tek satır** olarak üretir:
`01–31 Ağustos`, `supply=0,27846`, `withdrawal=1788,58071`.
Üç satırı toplayıp `3577,16142` yapmaz.

Ancak **eski run dosyaları bu sürüm tarafından yeniden hesaplanmaz**.
Eğer geçmiş run'ın normalize Parquet'i eski algoritma ile üretildiyse,
mevcut `approved_meter_normalized` da hatalı olabilir. Düzeltmenin sayısal
sonucunu güvenle doğrulamak için 2026-08 için v0.1.24+ sürümde yeni
**Tam yenileme** çekimi ve tek run seçimi gereklidir. Önceki ham veri
ve run'ları silmeyin.

## E0 teşhis dosyalarını bulma

`diagnose_merge.py` yalnız yerel diske rapor yazar; varsayılan konum
Windows `AppData` altında ve genellikle gizlidir. Dosyalar üretilmişse
komut artık tam yollarını da yazdırır:

- `summary.json`
- `examples.csv` (maskeli)
- `unmatched_details.parquet` (tam kimlikler içerebilir; paylaşmayın)

Mevcut raporu doğrudan açma (örnek, kendi çıktınızdaki klasör adını kullanın):

```powershell
explorer.exe "$env:LOCALAPPDATA\LUMDesktop\cache\merge_diagnostics\2026-09-20261012T100840-480dbf0d"
```

Yeni raporları **proje klasörü altında** kolay erişilebilir bir yere
kaydetmek için mevcut `--output-dir` seçeneğini kullanın:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_merge.py --config config.toml --period 2026-09 --dataset consumption --summary-run-id r-20261012T070531-19dce436 --meter-run-id r-20261012T095150-52ff0b20 --output-dir ".\LUM_Raporlar"
```

Komut, `LUM_Raporlar` içinde her çalıştırmada ayrı benzersiz klasör oluşturur.
EPYS/CAS isteği atmaz ve mevcut kaynak Parquet/manifest dosyalarını değiştirmez.
Maskeli CSV ve özet dosyalarını bile yalnız kurumun paylaşım politikasına
uygun biçimde paylaşın.
