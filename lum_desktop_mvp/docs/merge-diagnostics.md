# E0: LÜM Özet + Onaylı Sayaç Eşleştirme Teşhisi

Bu araç **3. Özet + Onaylı Sayaç Karşılaştırması** ekranının mevcut eşleştirme
sonuçlarını değiştirmeden analiz eder. **EPYS/CAS/TGT kullanmaz, internet isteği
atmaz, veriyi yeniden çekmez, ortak köke yazmaz.** Yalnız mevcut çekimlerin
manifestleri ve Parquet dosyaları okunur.

## Gereklilikler

- Kurumsal Windows makinede uygulamanın `.venv` sanal ortamı (Python 3.12–3.14);
  `duckdb`, `pyarrow`, `pytest` paketleri kurulu olmalı.
- Uygulama klasöründeki mevcut `config.toml` kullanılabilir. URL, TGT veya parola
  bu araçta gerekli değildir. Yapılandırma değiştirilmez.
- Seçilen dönem için `monthly_summary` ve `approved_meter` çekimlerinin teknik
  `run_id` değerleri gereklidir. Kimlikler yalnız seçtiğiniz **sabit geçmiş
  çekimlere** ait olmalı; işlem sürerken (`running`) tanılama reddedilir.
- Tam detay Parquet'i çok büyük olabileceğinden yerel diskte yeterli boş alan
  olmalı. Yüksek hacimde DuckDB geçici disk alanı da kullanır.

## Run ID'leri bulma

Uygulamadaki çekim listesinden teknik ID'yi (ör. `r-20260924T140930-e2d4128c`)
kopyalayabilirsiniz. Gerekirse `config.toml` içindeki `common_root_dir` altında
`manifests/runs/` klasöründeki ilgili `.json` dosyalarını inceleyin.
Manifestin `group` değeri özet çekiminde `monthly_summary`, sayaç çekiminde
`approved_meter` olmalıdır. Her iki manifestin `period` değeri komuttaki
`--period` ile aynı olmalıdır. Teknik çekim ID'leri değişmez.

## Çalıştırma

LÜM Desktop ZIP'ini açtığınız uygulama klasöründe bir PowerShell penceresi açın:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_merge.py --config config.toml --period 2026-08 --dataset consumption --summary-run-id r-... --meter-run-id r-...
```

`r-...` bölümlerini kendi iki çekiminizin teknik Run ID'leriyle değiştirin.
`--dataset` için `production`, `consumption`, `irregularity` kullanılabilir.
Sayaç kaynağı, tıpkı üçüncü ekran gibi, run içinde varsa
`approved_meter_normalized`, yoksa `approved_meter` olarak seçilir.

Varsayılan çıktı yerel `%LOCALAPPDATA%\LUMDesktop\cache\merge_diagnostics`
klasörüdür (veya `config.toml` içindeki `[paths].local_cache_dir` altındadır).
Yerel bir dizin için `--output-dir "C:\LUM_Teshis"` kullanabilirsiniz.
**Ortak kökteki bir klasör hedef gösterilirse işlem reddedilir.**

### Çıktı dosyaları

Her çalıştırma benzersiz tarih ve ID'li klasör oluşturur:

- `summary.json`: özet satır, eşleşen/eşleşmeyen özet satır, tam LEFT JOIN
  sonuç satırları, satır çoğalması, null/tekrar sayıları, hipotez frekansları,
  kısmi çekim uyarıları. Gizli anahtar, parola, URL, dosya yolu barındırmaz.
- `examples.csv`: en fazla 30 temsilî eşleşmeyen kayıt. Kimlik alanları
  **varsayılan olarak maskelidir**. `--sample-size 20` ile 20–50 arası
  değiştirilebilir. Maskeli dosya dahi kurumsal veri paylaşım politikalarına
  göre değerlendirilmelidir.
- `unmatched_details.parquet`: **bütün eşleşmeyen özet satırlarının** satır bazlı
  teşhis ayrıntısı. Tekrarlanan özet satırları çıkarılmaz. Ham sayaç/ETSO kimlik
  alanlarını içerir; kurum dışına paylaşmayın.

Önce **`summary.json`** ve kurumsal veri paylaşım politikanız izin veriyorsa
**maskeli `examples.csv`** dosyalarını paylaşın. Tam ayrıntı Parquet'i ancak
özel olarak gerekli görülürse ve kurum veri güvenliği kuralları uygunsa
aktarılmalıdır. `config.toml`, TGT, kullanıcı adı veya parola paylaşmayın.

Ham kimlikleri CSV'ye bilinçli olarak yazmak için `--unmasked-sample` kullanılabilir.
Bu seçenekte CSV'yi güvenli yerelde saklayın; paylaşım için kullanmayın.

### Metriklerin anlamı

- `summary_rows`: seçilmiş özet Parquet'indeki toplam satır (tekrarlananlar dahil).
- `matched_summary_rows`: mevcut **birebir** sayaç ID + `_lum_period` koşuluyla
  en az bir sayaç kaydı bulunan özet satırı.
- `unmatched_summary_rows`: mevcut `LEFT JOIN` koşulunda sayaç kaydı olmayan
  özet satırı, **tüm satırlar** dahil.
- `merged_result_rows`: üçüncü ekranın aynı koşulla ürettiği sonuç satırı.
- `fanout_extra_rows`: sayaç versiyonları nedeniyle çoğalan sonuç satırları.
  Formül: `merged_result_rows - summary_rows`.
- `hypotheses`: ham kimliği kırpma, harf eşitliği, görünmez karakter, baştaki
  sıfır, dönem ayı, EIC çıkarma, alternatif kimlik alanı, normalize edilmiş
  sayaçtan düşmüş kayıt veya dönem uyuşmazlığına **aday** kayıtların sayısı.
  Aynı satırda birden fazla hipotez doğru olabilir; bunları toplamayın.
- `classification`: `null_key`, `ambiguous`, `candidate_only`, `unexplained`.
  `ambiguous` birden fazla aday veya çakışan hipotez anlamına gelebilir;
  bunlar **kesin veri eşleşmesi** değildir.

Normalizasyon hipotezleri sadece açıklama önerir; hiçbir alternatif aday gerçek
üçüncü ekranın `LEFT JOIN` sonucuna eklenmez. `eic_40z` için mevcut
`40Z`/`[4:-1]`/sol-sıfır kuralı örnek alınır. Veri tipleri, dönem ayrıntısı ve
sayaç versiyonları gerçekte ne anlama geliyor, sonuçlardan sonra değerlendirilecektir.

## Sorun giderme

- `Dönem ... uyuşmuyor`: `--period` komuttaki incelenecek kaynak veri dönemidir;
  Run ID'deki tarih sadece çekim zamanıdır. Örneğin Eylül 2026 verisi için
  `--period 2026-09` kullanın. Her iki seçili run manifestinin `period` değeri
  bu ayla aynı olmalıdır. Araç sessizce başka bir dönem veya *latest* run seçmez.
- `Parquet bulunamadı`: manifestteki dosyalar taşınmış olabilir; arşivi veya
  ortak disk erişimini kontrol edin. Dosya indirme/otomatik düzeltme yoktur.
- `Çekim hâlen devam ediyor`: çalışan run bittikten sonra sabit bir snapshot
  ile yeniden deneyin. Kısmi (`partial`) run incelenebilir; raporda işaretlenir.
- `Rapor çıktısı ortak veri kökünün içinde olamaz`: `--output-dir` ile yerel
  diskte başka bir klasör seçin. Ağ sürücüsüne çıktı yazmayın.
- `satır sayısı uyuşmuyor` / SQL bellek veya disk hatası: rapor **tamamlandı**
  diye yayımlanmaz; büyük kaynakları sorgulamak için yerel disk alanını ve
  başka bir işlem tarafından değiştirilen dosya olup olmadığını kontrol edin.
  Eksik/geçici `.merge-incomplete-*` klasörünü güvenli biçimde temizleyip
  tekrar çalıştırabilirsiniz.
- `ModuleNotFoundError: duckdb` veya `pyarrow`: komutu, LÜM Desktop için
  paketlerin kurulu olduğu aynı `.venv` Python ile çalıştırdığınızdan emin olun.

## Yerel doğrulama (isteğe bağlı)

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_merge_diagnostic_sources.py tests\test_merge_diagnostic_baseline.py tests\test_merge_diagnostic_rules.py tests\test_merge_diagnostic_output.py tests\test_merge_diagnostic_cli.py -q
```

Tanı sırasında canlı EPYS servisine veya veri çekme pipeline'larına dokunulmaz.
Bu **E0 teşhisi** hata düzeltmesi değildir; gerçek rapordaki neden dağılımı
incelendikten sonra gerekiyorsa ayrı bir **E1 eşleştirme düzeltmesi** hazırlanır.

### Windows'ta `WinError 1314` ile test atlama

Kurumsal Windows kullanıcısının `Path.symlink_to` izni yoksa iki güvenlik
testinin sembolik bağlantı oluşturma adımı çalıştırılamaz. E0 Windows test
düzeltmesi bu **iki symlink senaryosunu** yalnızca `WinError 1314` durumunda
`SKIPPED` işaretler; gerçek Windows izinlerini yükseltmenize gerek yoktur.
Diğer manifest yolu/erişim kontrolleri çalışmaya devam eder. Symlink dışına
kaçış testi, symlink oluşturma izni olan sistemlerde gerçekten çalıştırılır.
Bu durum, teşhis aracının normal manifestlere erişemeyeceği anlamına gelmez.
