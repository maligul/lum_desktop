# LÜM – Saatlik tüketim performans teşhisi (A1)

**Sürüm:** v0.1.22-A1 (v0.1.21 tabanı)  
**Kapsam:** 4. ekranın `hourly_detail` üretim/tüketim servisleri.  
**Önemli:** EPYS ve CAS canlı isteklerini yalnızca şirket bilgisayarında ve kullanıcı kontrolünde çalıştırın. Aşağıdaki önizleme modunda canlı istek yapılmaz.

## Kurulum

1. v0.1.22-A1 ZIP'ini v0.1.21'den ayrı klasöre açın. Çalışan programı veya veri klasörünü silmeyin.
2. **Kendi** `config.toml` dosyanızı bu yeni klasöre kopyalayın. Şifre, servis URL'si, `config.toml`, TGT veya gerçek ortak klasör içeriğini buraya göndermeyin.
3. Önce eski sanal ortamınızdan bağımsız veya kurulu ortamda `python -m pytest tests/test_hourly_speed_diagnostic.py tests/test_api_diagnostic_events.py -q` çalıştırabilirsiniz. `.venv` kullanıyorsanız aşağıdaki komutlardaki Python yolunu kullanın.
4. Komutları proje klasörü `lum_desktop_mvp` içinde çalıştırın.

## 1. Önizleme (ağa bağlanmaz)

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_hourly_speed.py --config config.toml --period 2026-08 --dataset consumption --per-dataset 50 --worker-levels 4,8,12 --max-attempts 1 --output hourly_consumption_comparison.json
```

Bu komut, yalnızca yerel/ortak alandaki **mevcut aylık özet Parquet** kaydından tüketim ID'lerini okur, 50 ID örnekler ve 4/8/12 worker turunu gösterir. **`--execute` bulunmadığından TGT/CAS veya EPYS çağrısı yapmaz; JSON rapor da yazmaz.** `config.toml` içindeki CAS ve tüketim servisi URL alanlarının doldurulmuş olması gerekir; üretim URL'si gerekli değildir.

## 2. Kontrollü canlı ölçüm (kullanıcı bilgisayarında)

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_hourly_speed.py --config config.toml --period 2026-08 --dataset consumption --per-dataset 50 --worker-levels 4,8,12 --max-attempts 1 --output hourly_consumption_comparison.json --execute
```

- Kullanıcı adı ve parola istenebilir; parola ekranda görünmez. Parola ve TGT JSON'a yazılmaz.
- 50 **aynı kaynak ID**, worker=4 sonra 8 sonra 12 şeklinde kullanılır. **Bir turda hata olursa sonraki tur başlatılmaz.** Hatalı turun özeti de kaydedilir.
- Her biten turdan sonra belirtilen JSON dosyası **atomik olarak** güncellenir. Programın ani kesilmesi halinde son tamamlanmış tur korunur; yarım kalan tur raporda olmayabilir.
- Veri işlenir ve bırakılır: **yeni saatlik Parquet, manifest, ETL checkpoint veya tamamlama kaydı oluşturulmaz.** Var olan veri klasörü değiştirilmez; yalnızca belirtilen rapor dosyası yazılır.
- İlk turdaki ilk bağlantı ve CAS TGT alma/bekleme etkisi toplam ölçüme dahildir; önceden gizli ısınma isteği gönderilmez.
- `--max-attempts 1` ayarı transport retry limitidir; tek ID bazen 401/403 nedeniyle ikinci bir yetkilendirme çağrısı yapabilir. Fiziksel HTTP sayısına eşit değildir.
- Bu testte yazma/Parquet/ortak klasör maliyetleri **ölçülmez**.

## 3. Sonuçların değerlendirilmesi

JSON'daki `schema_version=2`, `source_monthly_run_id`, `sample_ids_by_dataset` ve `rounds` ile tur bazlı karşılaştırma yapılır. Her turda `summary[0]` üzerinden `success_per_second`, `completed_per_second`, `rows_per_second`, `p50_seconds`, `p95_seconds`, `p99_seconds`, `errors`, `elapsed_seconds` okunur.

`api_timing_summary` ile (varsa) `tgt_seconds`, `http_seconds`, `json_seconds` ve `validation_seconds` zamanlarını inceleyebilirsiniz. **Bu süreler ayrı worker'lardan paralel toplandığı için toplandığında duvar süresi oluşmaz.** `response_elapsed_seconds` yalnızca yanıt başlığına kadar ölçülen kitaplık süresidir; saf EPYS işlem/SQL süresi değildir. `body_bytes` sıkıştırılmış ağ transferi değil, açılmış yanıt gövdesinin bayt sayısıdır. Transport retry gözlenemediğinde `null` kullanılır; sıfır varsayılmamalıdır.

50 ID örnekleminde p99 istatistiksel açıdan oynaktır. Sıralı turlar servis yükü ve önbellekten etkilenebilir. Gerekirse kullanıcı seçimiyle aynı ID listesi ve ters seviyeler (`--worker-levels 12,8,4`) tekrar ölçülür. İlk sonuçlar güvenli ve tutarlıysa `16,20` ayrıca değerlendirilebilir; **uygulamanın kalıcı worker ayarı otomatik değişmez.** Hata oranı artıyorsa yüksek worker daha hızlı sayılsa bile tercih edilmeyebilir.

**Raporu paylaşmadan önce:** Şirket politikalarını uygulayın. Kaynak `source_id` bilgileri kurumsal olabilir. Tam servis URL'si, TGT, parola, header ve yanıt gövdesi rapora dahil edilmez. Rapor yolunda kişisel/kurumsal konum bulunmaması için yalnız dosya adını kullanın. Test çıktılarında hata varsa parolaları/URL'leri göndermeyin.

## 4. İşe yarayacak minimum çıktı

Yalnız şu JSON alanları veya redakte edilmiş ilgili dosya yeterlidir: `rounds[].workers`, `rounds[].elapsed_seconds`, `rounds[].summary`, `rounds[].api_timing_summary`, `stop_reason`. Aynı anda sistemde normal 4/5/6. ekran çekimi çalıştırmayın.

## Geri dönüş

Sorun olursa v0.1.21 ZIP'inden açılan eski klasöre dönün. A1, saatlik veriyi, katalogları veya config değerlerini kalıcı olarak değiştirmez. A2 kilit ve A3 devam düzeltmeleri bu pakette yoktur.
