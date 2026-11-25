# v0.1.24: Onaylı Sayaç Toplu İstek Kurtarma ve Normalizasyon

## 1. Sorunların nedenleri

1. Önceki `ApprovedMeterPipeline._fetch_tasks` bir istek grubu için
   `post_all_pages()` hatası alırsa 10 sayacın tamamını bir hata olarak
   kaydediyordu. Bazı ID'ler eksik olsa bile başarılı, boş olmayan yanıtı
   tamamlandı sayıyordu. Bu yüzden eksik ID'ler gizli kalabiliyordu.
2. Önceki `meter_normalize.py` `meterId + version` ile gruplayarak aynı
   ayı kapsayan versiyonları ayrı satırlara yazıyordu. Örnek: 1–8 Eylül
   (`supply=80`), 9–30 Eylül (`supply=220`), 1–30 Eylül (`supply=300`)
   farklı versiyonlarda gelince üç normalize satırı oluşuyor ve bu satırlar
   toplandığında `600` elde ediliyordu.

Bunlar **bulunan yazılım davranışlarıdır**; E0'daki 155 eşleşmemenin
hepsinin bu iki nedenden kaynaklandığı henüz doğrulanmamıştır.

## 2. Yeni batch davranışı

- Normalde önce aynı 10'lu istek çalışır (worker, servis URL'si, payload
  alanları, dönem ve API retry ayarları değişmedi).
- Batch hata verirse veya bozuk yanıt dönerse gruptaki her ID **tek başına**
  `meterIds: [meter_id]` formatıyla aynı servise gönderilir.
- Batch başarılı ama 10 ID'den yalnız 9'unu döndürürse yalnız eksik ID
  için ayrı istek yapılır.
- Tekli sorgu başarılı olursa kaydı korunur; boş sonuç `empty`;
  hata oluşursa `approved_meter_single_retry` kaydı olarak saklanır.
- Her sayaç için ayrıca başarılı/başarısız outcome tutulur. Yarım bir
  batch resume edilirse başarılı ID'ler tekrar istenmez. Önceki sürümde
  başarıyla kapanmış 10'lu gruplar geriye dönük analiz edilmez.
- İlerleme mesajında `tekli kurtarma sorgusu` sayısı görülür. Kurtarma
  denemeleri yeni HTTP isteği oluşturduğu için hatalı batch çoksa çekim
  süresi artabilir.

## 3. Yeni normalizasyon davranışı

Birincil anahtar `meterId + effectiveDate` alanının `YYYY-MM` kısmıdır.
`effectiveDate` bulunmazsa tarih aralığının başlangıç ayı yedek olarak
kullanılır. `version` aynı dönem içindeki revizyon bilgisi olarak korunur,
ama farklı versiyonlar farklı sayaç gibi toplanmaz.

1. Aynı ayı kapsayan tek veya birden çok tam dönem (`_is_full`)
   varsa tek tam dönem satırı seçilir; sayı kolonları **tekrar toplanmaz**.
   Birden çok tam dönem satırının miktarları farklıysa kontrol durumu
   `birden_fazla_full_satır_tutarsız` olur ve daha dolu/yüksek sayısal
   `version` öncelikli kaydın değerleri saklanır.
2. Tam dönem yoksa, tarih aralıkları çakışmıyorsa sayaç miktarları
   (`supply`, `withdrawal`, `lossesSupply`, `lossesWithdrawal`) toplanır.
3. Tam dönem yok ve kısmi aralıklar çakışıyorsa güvenli bir toplam
   belirlenemez. Miktarlar `NULL` ve kontrol durumu
   `cakisan_araliklar_toplanmadi` olur. **Ham satırlar korunur.**

## 4. Test / yeniden çekim

Mevcut çalışan projeyi yedekleyin. Yeni ZIP'i ayrı klasörde açın ve mevcut
`.venv` ortamınızı kullanın; canlı EPYS bilgilerini bu yazışmaya göndermeyin.

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_meter_normalize_overlap.py tests\test_meter_request_recovery.py tests\test_meter_pipeline_recovery_wiring.py -q
```

Ardından uygulamada **Veri Yönetimi → Onaylı sayaç → Dönem 2026-09 → Tam yenileme**
seçin. Uygulama yeni run oluşturur. Yeni ve eski çekimi ayrı tutun.

Yeni onaylı sayaç `run_id` ile aynı LÜM özet `run_id` kullanarak E0 tanısını
tekrarlayın:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_merge.py --config config.toml --period 2026-09 --dataset consumption --summary-run-id ESKI_OZET_RUN_ID --meter-run-id YENI_ONAYLI_SAYAC_RUN_ID
```

E0 çıktısındaki `unmatched_summary_rows`, `meter_duplicate_key_groups` ve
`fanout_extra_rows` alanlarını önceki `summary.json` ile karşılaştırın.
**155 sayısının sıfıra inmesi garanti değildir**: kaynak veride gerçekten
olmayan sayaçlar, diğer kimlik biçimleri veya dönem farklılıkları ayrıca
incelenmelidir.

> Sürümün kapsamı yeni çekimlerdeki retry ve normalize mantığıdır. Eski
> Parquet dosyalarına müdahale edilmez. Daha önce normalize edilmiş bir
> run'a eksik ID ekleyerek devam edildiğinde eski normalize partition'ların
> yeniden üretilmesi ayrı bir geliştirmedir (A3); bu nedenle bu sürümde
> düzeltmeyi doğrulamak için **Tam yenileme** tercih edilmelidir.
