# LÜM Desktop — Kullanıcı Deneyimi, Veri Yaşam Döngüsü, Sözlük, Raporlama ve Eşleştirme Teşhisi

**Tarih:** 12.10.2026  
**Aşama:** Tasarım incelemesi — henüz uygulamaya alınmadı  
**Dayanak:** LUM Desktop MVP v0.1.22 A1, kullanıcıyla Paket A–E için yürütülen brainstorming kararları  
**Teknoloji:** Python 3.14 / PySide6 / DuckDB / Parquet / paylaşımlı dosya alanı  
**Kapsam:** 9 kullanıcı talebinin 5 bağımsız geliştirme paketi halinde gerçekleştirilmesi.

## 1. Amaç ve başarı tanımı

Uygulama, EPYS verilerini toplama görevini korurken ekip tarafından anlaşılabilir biçimde kullanılabilsin; yanlışlıkla başlatılan çekimler güvenle durdurulabilsin; gereksiz çekimler geri alınabilir biçimde silinebilsin; kullanıcılar ortak bir sütun terminolojisi kullanarak büyük Parquet verilerinden güvenilir pivot/rapor oluşturabilsin; üçüncü ekranda hatalı görünen eşleşmeler somut kanıtlarla teşhis edilsin.

**Değişmezler:**

1. **EPYS API isteği, payload, dönem formatı ve teknik `run_id` değiştirilmez.** Değişiklikler ilk etapta sunum düzeyindedir; `2026-09` gibi istek parametresi aynı kalır.
2. Mevcut ham Parquet şemaları ve geçmiş çekim kayıtları yeniden yazılmaz.
3. Ortak klasörde çok kullanıcılı kullanım, atomik kayıt, eşzamanlı düzenleme ve kilit güvenliği ele alınır.
4. Verinin yok edilmesi veya yeniden birleştirilmesi hiçbir zaman yalnız bir sütun etiketinin benzerliğine dayanmaz.
5. Büyük veri işlemleri DuckDB tarafında çalışır; GUI tek seferde milyonlarca satır yüklemez.
6. Teşhis çıktıları özel çalışma dosyalarıdır; EPYS sorgusu yapmaz, mevcut kaynakları değiştirmez.

## 2. Mevcut koda bağlanan noktalar

| Mevcut unsur | Tasarım bağlantısı |
|---|---|
| `storage/catalog.py` — `RunInfo.label`, `RunCatalog` | Okunabilir etiket, görünür run statüleri, çöp kutusu filtreleme |
| `desktop/screens/data_management.py` | Takvim, durdurma, kısmi çekime devam, veri seti yönetimi |
| `desktop/workers.py`, `etl/{monthly,approved_meter,hourly,approved_meter_hourly}.py` | İşbirlikçi durdurma işareti ve kontrol noktaları |
| `etl/run_store.py`, `paths.py` | Run manifesti, tamamlanan kaynak kimlikleri, durdurma/güvenli taşıma |
| `desktop/screens/base.py`, `desktop/table_model.py` | Sütun görünürlüğü/sırası, tarih gösterimi, sözlük etiketleri |
| `storage/query.py` — `QueryEngine.merged_source()` | Mevcut eşleşmeyi salt okunur yeniden üretme; rapor birleştirme ön kontrolü |
| `desktop/screens/merged.py` | Üçüncü ekranda tanılama başlatma ve sonuç görüntüleme |
| `storage/export.py` | Raporun seçili sütunlarına ve biçimlerine göre dışa aktarımı |
| `desktop/main_window.py` | Sözlük, Rapor Hazırla ve Çöp Kutusu erişimi |

Mevcut `merged_source()` anahtarı `CAST(summary.<summary_meter_id> AS VARCHAR) = CAST(meter.<approved_meter_id> AS VARCHAR)` ve ayrıca iki `_lum_period` alanının metin eşitliğidir. **Bu bir inceleme bulgusudur; hatanın doğrulanmış nedeni değildir.**

## 3. Paket A — Tarih ve kullanıcı dostu etiketler (talepler 1, 2, 5, 6)

**Onaylanan karar:** Teknik run ID korunur; yalnız ekranda tarih-saat gösterilir. API tarih parametreleri aynen kalır.

- Saatli değer: `gg.aa.yyyy - ss.dd` (24 saat biçimi); örnek `24.09.2026 - 14.09`.
- Saat içermeyen değer: `gg.aa.yyyy`; örnek `01.09.2026`.
- Eşit dakika etiketlerinde `run_id` sonundaki kısa ayırt edici ek gösterilir; tam ID ayrıntıda ve kopyalama yoluyla erişilebilir.
- İstanbul saat dilimi (`Europe/Istanbul`) sunum için esas alınır; timezone bilgisi olan timestamp dönüştürülür, timezone bilgisi olmayan eski kaynak tarihleri sessizce yanlış varsayımla dönüştürülmez.
- Tarih gösterimi merkezi bir formatlayıcıdan üretilir. Sorgulama, sıralama, filtreleme ve kaydedilen ham değerler orijinal tiplerde kalır. Tanınmayan/bozuk tarih değerleri sessizce kaybolmaz; ham değer gösterilir.
- Veri Yönetimi dönemi Qt takvimi ile seçilir. Kullanıcı bir gün seçer, ekranda tarih okunabilir görünür; kod **yalnız yıl ve ayı** alıp var olan `normalize_period` ile doğrular ve aynı `YYYY-MM` dönemini pipeline'a aktarır.
- Run seçimleri, çekim listeleri, tarih içerikli tablo hücreleri ve Excel dışa aktarımı için aynı sunum kuralları uygulanır; teknik/log çıktısı gerektiğinde özgün zaman damgasını korur.

**Kabul testleri:** Dönem seçiminden çıkan API parametresi değişmez; farklı kaynak zaman damgalarında doğru format; saat olmayan tarihe sahte `00.00` eklenmez; aynı dakikadaki iki run ayrı seçilebilir; sıralama kronolojik kalır.

## 4. Paket B — Güvenli durdurma, kısmi kayıt, geri dönüşümlü silme (talepler 3, 4)

### 4.1 İşbirlikçi durdurma

**Onaylanan karar:** `Durdur` isteği sonrası yeni ID/API işi dağıtılmaz; hâlihazırda uçuşta olan istekler kontrollü tamamlanır; başarılı batch'ler korunur. İşlem öldürme (`kill`) uygulanmaz.

- `Durdur` butonu yalnız aktif çekimde görünür/etkindir. İlk basışta tekrar basmaya gerek olmadan `Durdurma istendi` durumu gösterilir.
- Ortak bir `CancellationToken` işçi/ETL katmanına iletilir; iş planlama döngülerinde ve batch sınırlarında kontrol edilir. Worker başlatıldıktan sonra iptal edilmemiş olarak kabul edilmez.
- Tüm pipeline'lar (`monthly`, `approved_meter`, saatlik üretim/tüketim/usulsüzlük, onaylı sayaç saatlik/tek-üç zamanlı) için kontrol noktaları eklenir. İptal isteği, güvenli batch commit öncesi veri kaybettirmez.
- Run manifestinde `stop_requested_at`, `stopped_at`, `status=stopped_partial` (en az bir başarılı kayıt/batch varsa) veya `status=stopped_empty` (kullanılabilir veri yoksa) tutulur. `stopped_partial` görüntülenebilir ancak açıkça eksik olarak işaretlenir; `stopped_empty` tablo verisi kaynağı olarak gösterilmez. Her iki durum devam edilebilir durumlar arasında yer alır. Mevcut `success/partial/failed/running` durumları bozulmaz.
- Görünür ve analiz edilebilir kısmi çekimler açıkça **Kısmi / kullanıcı durdurdu** etiketini taşır. Eksik veri tam veriden ayırt edilir.
- Sonradan devam: önceden başarıyla tamamlanmış/boş dönmüş ID'lerin manifest/batch checkpoint kaydına göre atlanması, eksik/hatalıların yeniden sorgulanması; gerekli yerde önceki `run_id` ile bağın korunması. Mevcut pipeline'ların farklı yenileme davranışları uyarlanarak tek kavramsal `resume` sözleşmesine getirilir.
- Kullanıcı uygulamayı aniden kapatırsa iptal ile çökme aynı olay sayılmaz. Kilit/recovery kuralları ayrıca ele alınır; bekleyen istek hemen kesilecekmiş gibi süre garantisi verilmez.

### 4.2 Çöp Kutusu

**Onaylanan karar:** Normal `Sil` işlemi geri alınabilir; `Kalıcı sil` ayrı ve açık onay ister.

- Silme başlamadan önce grup, dönem, run, veri dosyası adedi/boyutu, bağımlı kayıtlar/raporlar ve işlemin diğer kullanıcıları etkileyeceği gösterilir.
- Aktif run ve hâlihazırda kullanılan/kilitli veri seti silinmez; kilitler tüm istemcilerce anlaşılabilecek biçimde kullanılır.
- Ortak kök içinde `.trash/` benzeri aynı dosya sistemi içindeki özel bir konumda silme kaydı, taşınan run manifesti ve veri dosyaları tutulur. İşlem kimliği, eski konum, silinme zamanı ve işlem yapan bilgisayar/kullanıcı bilgisi yazılır.
- Dosya/manifest taşıma işlemleri bir işlem günlüğü ve kurtarma kontrolüyle gerçekleştirilir; kopan ağ bağlantısı sonrasında yarım taşınmış kayıtlar `silindi` diye sessizce gösterilmez.
- Çöp Kutusu listesi, **Geri yükle**, **Kalıcı sil** işlemlerini barındırır. Geri yüklemede hedefte ad/yol çakışması varsa üzerine yazma yapılmaz; kullanıcıya bilgi verilir.
- Çöp Kutusu verisi, normal katalog sorgularından, tamamlanan ID endeksinden ve yeni rapor seçimlerinden hariç tutulur. Bu sayede yanlışlıkla başka bir çekimin tamamlandığı varsayılmaz.
- Çekimlere bağlı rapor şablonları silinmez; eksik kaynak bilgisiyle açılır ve veri geri yüklenirse yeniden çözümlenir. Kalıcı silmede ayrıca bağımlılık uyarısı verilir.
- Paylaşılan fiziksel dosya başka aktif run tarafından referans ediliyorsa dosya otomatik silinmez; önce bağımlılık durumu çözülür. Dosya sistemi erişim izinleri aşılmaya çalışılmaz.

**Kabul testleri:** 10k ID'lik sahte yükte durdurup başarıyla tamamlanan kaynakları koruma; yeniden başlatınca çift kaydı önleme; ağ paylaşımında eşzamanlı silmeyi reddetme; çöp kutusuna taşı/geri getir işlemlerinin katalog görünürlüğü; yarım taşıma sonrası kurtarma; kalıcı silmenin aktif kilitte engellenmesi.

## 5. Paket C — Ortak sütun sözlüğü ve alan semantiği (talep 8)

**Onaylanan kararlar:** Tek ortak sözlük; tüm kullanıcılar düzenleyebilir; değişiklik geçmişi/geri alma vardır; farklı kaynak alanlarını raporda birleştirme **kullanıcı onayına** bağlıdır.

- Sözlük birimi: `(dataset/group, fiziksel_sütun_ismi)`; belirli bir run'a sabitlenmez. Mevcut run manifestlerinin kolon şemalarından alanlar keşfedilir, gerekirse DuckDB ile metadata okunur.
- Her kayıtta `display_name`, `canonical_field` (opsiyonel), `data_type`, `semantic_type` (tarih/dönem/sayaç kimliği/ölçü vb.), `unit`, `default_aggregation` (opsiyonel), `revision` bulunur.
- Örnek: `approved_meter.effectiveDate` ve `monthly_summary.period` her ikisi `Dönem` olarak gösterilir ve `period_month` ortak alanına bağlanabilir. Ancak ortak ad, tek başına join anahtarı değildir.
- Alan dönüşümleri açık tanımlanır: ay başlangıç tarihi ↔ `YYYY-MM`; boş/null/değeri çözülemeyen kayıtlar ayrıca görünür. Kimlik dönüşümlerinde baştaki sıfır gibi anlamlı unsurlar kendiliğinden atılmaz.
- Kullanıcı değişiklikleri, ortak kökte versiyonlu JSON (veya mevcut dosya sistemi altyapısına uygun eşdeğer) ile atomik saklanır. Yazma işlemi kısa süreli ortak kilit ve sürüm önkoşuluyla yapılır; eski ekranın yeni tanımı habersizce ezmesi engellenir.
- Revizyon geçmişinde işlem zamanı, işletim sistemi kullanıcı adı ve önce/sonra kaydı bulunur; `Geri al` yeni bir revizyon oluşturur. Kullanıcı adı düzenleme yetkisi yerine izlenebilirlik içindir.
- Kaynak sütunların fiziksel adları değişmez. UI/Excel'deki görünen başlıklar sözlükten üretilir. Kaynak-dataset bazlı aynı görünen ada sahip iki alan tablo içinde birlikte bulunuyorsa başlıklara kaynak ayracı eklenerek çakışma önlenir.

**Kabul testleri:** Farklı makinelerden çakışan iki yazı güvenli reddedilir; geçmiş/güncel revizyon görüntülenir; geri alma veriye dokunmaz; `effectiveDate`/`period` görünür başlıkları eşit olabilir ama tek başına JOIN çalıştırmaz.

## 6. Paket D — Esnek veri görünümü ve rapor oluşturma (talep 7)

**Onaylanan kararlar:** Hem tabloda basit sütun seçimi hem bağımsız `Rapor Hazırla` ekranı; kişisel ve ortak rapor şablonları; akıllı fakat kullanıcıca değiştirilebilir toplulaştırma; her çoklu kaynak birleştirmesinden önce eşleşme ve çoğalma doğrulaması.

### 6.1 Normal veri görüntüleme

- Mevcut tablo ekranında **Sütunları düzenle**: göster/gizle, yeniden sırala, görünür başlık ve isteğe bağlı görünüm kaydetme.
- Tarih hücresi sunumu Paket A, sütun başlığı Paket C ile aynı formatlayıcıyı kullanır. Sıralama/filtreleme fiziksel değerleri kullanır.
- Excel dışa aktarımında seçili görünür sütunların düzeni ve sözlük başlıkları korunur; kullanıcının ham kolon isimleriyle veri aktarması için ayrıca seçenek bulunur.

### 6.2 Rapor Hazırla

- Rapor adımları: kaynak run/dataset seç → alan seç → isteğe bağlı kaynak eşleştir → tarih çözünürlüğü ve satır/sütun gruplarını tanımla → ölçü/toplulaştırma seç → doğrulama önizle → sorgula → kaydet/Excel aktar.
- DuckDB üzerinden kontrollü SQL üretimi kullanılır; alan adları metadata allowlist'iyle doğrulanır ve doğru şekilde quote edilir. Kullanıcı girdileri SQL cümlesi olarak çalıştırılmaz.
- Saatlik → günlük → aylık geçişi etiket kaldırma değil, **yeni GROUP BY + ölçü agregasyonu** işlemidir. Zaman çözünürlüğü ve gün sınırı İstanbul saat dilimine uygun şekilde tanımlanır.
- Toplam/ortalama/min/max/ilk/son/kayıt sayısı/benzersiz sayım desteklenir. Sözlükte birimi belli MWh türü için toplam önerilebilir; MW/kW güç, fiyat, oran gibi ölçüler otomatik toplanmaz. Ağırlıklı ortalama ancak ağırlık sütunu açık seçildiyse yapılır; belirsiz alanlarda yöntem kullanıcıdan istenir.
- Pivot seçili anahtarlar üzerinden yeniden üretilebilir. Tekilleştirme kuralı belirtilmeden sayısal değer düşürülmez; beklenmeyen gruplama fan-out'u görünür.
- Rapor tanımı **dosya yolu yerine kaynak kimliği** (`run_id`, dataset), sözlük sürümü ve sorgu kuralları tutan versioned JSON olarak saklanır. Kişisel kayıtlar makine/kullanıcı alanında, ortak kayıtlar ortak kökte bulunur; şablon düzenlemeleri kaynak Parquet'i değiştirmez.
- Yüksek hacimde önizleme sayfalıdır; veri bütünü RAM'e çekilmez. Excel'in satır sınırı aşıldığında kullanıcıya bölme/filtreleme yönlendirmesi gösterilir.

### 6.3 Çoklu kaynak eşleştirmesi

- Sözlükte ortak alanlar varsa eşleştirme **önerilir**, kullanıcı kaynak alanları, dönüştürme, join türü ve granülerliği onaylar.
- Ön denetim: her kaynak satır sayısı, null anahtarlar, benzersiz anahtarlar, çokluk (`1:1`, `1:N`, `N:1`, `N:N`), eşleşen/eşleşmeyen anahtarlar ve **tahmini/gerçek join sonucu satır çoğalması**. Test planı seçilen kapsamı ölçer; veri örneklemesi kullanılırsa bunun tahmin olduğu açık etiketlenir.
- N:N eşleşmede sayısal ölçüler otomatik toplamaya alınmaz; kullanıcıya önce kaynakları doğru granülerlikte toplama, anahtarı değiştirme veya açık risk onayı sunulur.
- Raporun birleştirme sonucu ile üçüncü ekranın mevcut birleştirmesi aynı varsayımlara sahip olmak zorunda değildir; her raporun ilişkisel tanımı kendi şablonunda açıkça tutulur.

**Kabul testleri:** Aynı güne ait 24 adet 1 MWh saatlik değerin günlük 24 MWh toplamına dönüşmesi, aylık toplamanın aynı sonucu vermesi; fiyatın varsayılan toplanmaması; join çoğalmasının raporda yakalanması; raporun kaydedilip açılması; kaynak silinince anlaşılır eksik kaynak durumu; 1M+ satırda sayfalı önizleme.

## 7. Paket E — Üçüncü ekran eşleştirme teşhisi (talep 9)

**Onaylanan karar:** Seçilen dönemde mevcut LÜM Özet ve Onaylı Sayaç çekimlerinin **tüm eşleşmeyen kayıtları** salt okunur incelenecek. Dar bir örneklemle sınırlı kalınmayacak.

### 7.1 Girdiler ve temel yaklaşım

- Kullanıcı dönem, özet run ID ve onaylı sayaç run ID seçer; teşhis modülü bu run'ların katalogdan çözülmüş Parquet dosyalarını açar.
- İlk adım, `QueryEngine.merged_source()` tarafından kullanılan **mevcut join koşulunu** birebir uygular. Toplam özet satırı, eşleşmiş özet satırı, eşleşmemiş özet satırı, çoklu sayaç eşleşmesi ve sonuç satırı sayısı raporlanır.
- İkinci adım, **teşhis amaçlı** normalizasyon hipotezlerini ayrı ayrı hesaplar: kimliğin baş/son boşlukları, gizli karakterler, harf büyüklüğü, tip/baştaki sıfır, varsa EIC'den meterId türetme kuralı, dönem biçimi/ay eşleştirmesi, null, yanlış sütun eşlemesi, tekrar/versiyon ve kaynak filtreleri.
- Dönüşümlerin her biri ayrı delil olarak sunulur; birbirine karışmaz. Normalizasyon yalnızca 'eşleşebilirdi' sınıflandırmasında kullanılacak; üretim ekranının join'i değiştirilmez.
- Benzer değerlerden rastgele eşleşme oluşturulmaz. Çoğalan alternatif eşleşmeler `belirsiz/çoklu` olarak sınıflandırılır; kesin kurtarılabilir diye raporlanmaz.

### 7.2 Çıktılar

- Küçük JSON özet: seçilen run kimlikleri, tam kaynak satır sayıları, join sonuç sayıları, eşleşme yüzdeleri, hipotez bazında aday sayıları, iki tarafa ait tekrarlı anahtar istatistikleri ve veri sürümü.
- CSV (veya büyük hacimde Parquet) ayrıntı: **tüm** eşleşmeyen özet kayıtları, ham anahtarlar, dönemi, normalizasyon izleri, sınıflandırma ve (varsa) kaynak tarafındaki aday anahtarlar.
- 20–50 adet temsilî sorun örneği ayrıca raporda yer alır; bu örnekler tam taramanın yerini tutmaz.
- Teşhis dosyaları varsayılan olarak kullanıcı bilgisayarındaki yerel tanı klasöründe oluşturulur. Kullanıcı paylaşmadan önce hassas kimliklerin maskeleme seçeneği sunulur.
- Kapsam, CLI ile Windows'ta çalışabilir; sonrasında Veri Yönetimi/3. ekrandan tetiklenebilir. Canlı EPYS çağrısı veya ham Parquet'e yazma yoktur.

### 7.3 Düzeltme kararı

- İlk sürüm yalnız kanıt üretir. Kullanıcı teşhis JSON ve gerekirse sınırlı/maskeli örnekleri paylaştığında gerçek kök neden belirlenecek; ardından ayrı bir **bug-fix tasarım ve test** adımıyla eşleştirme kodu değiştirilecektir.
- İlerideki Paket D eşleşme doğrulama motoru bu tanılama sonuçlarında test edilmiş anahtar normalizasyonlarını yeniden kullanabilir, ancak **Paket E'nin güvenli tanılama ilkesi önce gelir**.

**Kabul testleri:** Bilinen tam eşleşme, boşluk nedeniyle kaçan eşleşme, başta sıfır, farklı dönem temsili, aynı anahtara birden fazla sayaç versiyonu, null alan, sahte pozitif normalizasyon ve tüm eşleşmeyen kayıtların dosyada bulunması. Öncesi/sonrası ham dosya hash'leri aynı kalır; hiçbir API isteği oluşmaz.

## 8. Arayüz ve veri sorumluluk sınırları

| Katman / yeni bileşen | Sorumluluk | Bağımlılık |
|---|---|---|
| `desktop/formatting.py` (öneri) | Tarih, run ve görünen sütun başlığı biçimi | Salt metadata/sözlük |
| `etl/cancellation.py` (öneri) | Durdur isteği, checkpoint sözleşmesi | ETL pipeline'ları |
| `storage/trash.py` (öneri) | Çöp kutusu işlem günlüğü, taşıma/geri alma | RootLayout, RunCatalog, kilit |
| `storage/dictionary.py` (öneri) | Ortak sütun sözlüğü, sürümleme, çatışma çözümü | Paylaşımlı JSON/atomik yazma |
| `storage/reporting.py` (öneri) | Geçerli rapor tanımı, DuckDB sorgu/aggregate/join | QueryEngine, dictionary, catalog |
| `storage/merge_diagnostics.py` (öneri) | Mevcut join'in tekrarı ve tam tarama sınıflandırması | QueryEngine, catalog; salt okunur |
| `desktop/screens/report_builder.py` vb. (öneri) | Tasarımın kullanıcı arayüzü | Yukarıdaki servisler |

Dosya isimleri **kesin uygulanmış dosyalar değil**, bağımlılıkları ayırmak için önerilen modül sınırlarıdır. Bir modül diğerinin GUI içeriğini doğrudan bilmeyecektir.

## 9. Sürümleme ve yürütme sırası

Bu tek tasarım belgesi beş paketin ortak ilkelerini toplar. Gerçek geliştirme için her paket **ayrı ve test edilebilir değişiklik serisi** olarak planlanacaktır.

1. **E0 — Salt okunur eşleştirme teşhisi.** Mevcut üçüncü ekranı değiştirmeden sorunu ölçer; hızlı ve düşük riskli doğruluk kazanımı sağlar.
2. **A — Tarih/etiket/takvim.** Yalnız sunum/UI katmanı; format API'ye sızmaz.
3. **B1 — Durdurma + kısmi devam.** Mevcut A2 kilit güvenliği ve A3 kurtarma tasarımlarıyla aynı iş akışına bağlanır; salt GUI stop butonu olarak bırakılmaz.
4. **B2 — Çöp Kutusu.** Kilit ve çoklu kullanıcı testi tamamlandıktan sonra açılır.
5. **C — Ortak sütun sözlüğü.** Önce veri modeli/kilit/geçmiş, sonra GUI/başlıkları etkileme.
6. **D1 — Tabloda sütun seçimi ve rapor şablonu altyapısı.** Paket A+C'yi yeniden kullanır.
7. **D2 — Pivot, tarih çözünürlüğü, agregasyon.** DuckDB + doğru ölçü türleri.
8. **D3 — Çoklu kaynak join/doğrulama.** E0 tanı mantığından ve C semantiğinden yararlanır.
9. **E1 — Kanıta dayalı birleşim bug fix'i.** E0 gerçek veride çalışıp çıktı incelendikten sonra ayrı testlerle gerçekleştirilir; E1'in yeri sonuçlara göre öne alınabilir.

**Neden E0 önce?** Üçüncü ekranın veriyi yanlış eşleştirmesi olası bir veri doğruluğu sorunudur. Yeni rapor oluşturucuya bu belirsizliği taşımadan önce mevcut davranışı ölçmek önemlidir. E0 kaynakları değiştirmez; diğer paketlere bağımlılığı düşüktür.

## 10. Teslim ve doğrulama ölçütleri

- Her aşamada testler (birim + entegrasyon), önceki test kümesi ve Windows/SMB kullanım senaryoları kontrol edilecek.
- Üretim EPYS servislerine test ortamından erişilmediği için yalnız yerel sahte veri/fixture ile otomatik test yapılabilir; canlı test kullanıcı bilgisayarında isteğe bağlı çalıştırılacak.
- Paket A API değişmezliği, Paket B veri kaybı/yarım işlem kurtarma, Paket C eşzamanlı yazma, Paket D matematiksel doğruluk, Paket E no-write güvenliği ana kabul kapılarıdır.
- Kullanıcı onaylamadan üretim veri dizinlerinde toplu taşıma/temizleme denemesi yapılmaz.
- Çıktı, her paket için ayrı sürümlü ZIP, değişiklik notu ve çalıştırılacak kısa doğrulama adımları olacaktır.

## 11. Kapsam dışı / sonraya bırakılanlar

- Power BI/Oracle BI ile tam uyumluluk veya ticari BI motorunun gömülmesi; ilk hedef yerel ve büyük veride çalışan güvenli bir PySide6 + DuckDB tasarımıdır.
- ETL sırasında çalışan HTTP isteğini zorla öldürme.
- Sözlük ortak alanları benzeşiyor diye kontrolsüz otomatik join.
- Kısmi verileri varsayılan olarak eksiksizmiş gibi raporlama.
- Salt okunur E0 aşamasında üçüncü ekran birleşim algoritmasını değiştirme.

## 12. Tasarım onayı ve sonraki aşama

**Brainstorming onayları:** Paket A sunum formatı; Paket B kısmi veri koruma + Çöp Kutusu; Paket C ortak sözlük + herkese düzenleme + geçmiş + kullanıcı onaylı eşleştirme; Paket D kişisel/ortak rapor + akıllı kullanıcı denetimli agregasyon + join ön doğrulaması; Paket E tüm eşleşmeyen kayıtlar için salt okunur tanı.

**Bekleyen tek kapı:** Bu **yazılı tasarım belgesinin** kullanıcı tarafından incelenip onaylanması. Sonrasında `superpowers/writing-plans` ile **ilk alt proje E0** için test ve değişiklik sıralaması içeren ayrıntılı uygulama planı hazırlanır. Henüz uygulama kodu yazılmaz.
