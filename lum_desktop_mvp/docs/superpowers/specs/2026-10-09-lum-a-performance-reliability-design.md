# LÜM Desktop: A yaklaşımı tasarımı

**Tarih:** 9 Ekim 2026  
**Temel sürüm:** LUM_Desktop_MVP_v0.1.21.zip  
**Durum:** A yaklaşımı kullanıcı tarafından seçildi. Bu yazılı tasarım incelemeye sunuluyor; uygulama kodu değiştirilmedi.  
**Kapsam:** 4. ekranın saatlik üretim/tüketim akışı; öncelik tüketim.  
**Sınır:** Buradan EPYS/CAS canlı isteği yok. Canlı performans ve Windows/ortak klasör doğrulaması kullanıcının bilgisayarında yapılacak.

## 1. Amaç ve başarı ölçütü

Mevcut çekim motorunu koruyarak tüketim yavaşlığının hangi aşamada oluştuğunu ölçmek; uzun çekimlerde ikinci yazıcı, gereksiz yeniden sorgulama ve yanıltıcı ilerleme durumlarını azaltmak.

Başarı, belirli bir hızlanma oranı vaadi değildir. Başarı; aynı kaynak ID kümesinde karşılaştırılabilir ölçüm, kayıt bütünlüğü, güvenli tek yazıcı ve doğrulanmış kayıtlardan devam edebilmedir. Worker artışıyla hızlanma olmazsa bu da geçerli bir teşhis sonucudur.

## 2. Değişmeyecek kararlar

Mevcut masaüstü yapısı, ID başına POST isteği, worker başına Session, sınırlı paralel yürütme, tek yazıcı, yerel Parquet hazırlama ve ortak alana aktarım korunur. Async motor, yeni sunucu, yeni API adresi, toplu ID endpoint'i veya harici iş kuyruğu eklenmez.

Gerçek config.toml, kullanıcının mevcut worker/timeout/retry değerleri ve saklanmış veriler otomatik değiştirilmez. Teşhis seçenekleri yalnızca ilgili test çalıştırmasına uygulanır. TLS doğrulaması ve sertifika yapılandırması performans amacıyla gevşetilmez.

5/6. ekranların onaylı sayaç iş kuralları yeniden tasarlanmaz. Ancak ortak ApiClient ve FileLock değişiklikleri bu akışlara da dokunduğu için gerileme testleri zorunludur.

## 3. Kaynak koduna dayanan başlangıç durumu

Aşağıdaki konumlar temel sürümde yeniden okundu. Bunlar bu tasarımın dayanaklarıdır; yeni test sonucu değildir.

| Konu | Temel sürümde konum | Tasarıma etkisi |
|---|---|---|
| Session ve retry zaten var | src/lum_app/api/client.py:18-54 | Bağlantı yönetimini baştan yazmak yerine ölçüm eklenir. |
| İstek ve JSON sınırları | src/lum_app/api/client.py:82-125 | Aşama süreleri mevcut davranış korunarak ayrıştırılır. |
| Kaynak her başlatmada son aylık özetten alınıyor | src/lum_app/etl/hourly.py:51-55 | Devam işleminde kaynak sürümü sabitlenir. |
| Saatlik motor resume_run_id kabul ediyor | src/lum_app/etl/hourly.py:57-117 | Mevcut devam altyapısı tamamlanır. |
| Arayüzde otomatik devam yalnızca approved_meter için | src/lum_app/desktop/screens/data_management.py:131-173 | Saatlik akış için uygun aday seçimi eklenir. |
| Yaşı geçen kilit taşınabiliyor; çıkışta sahiplik kontrolü yok | src/lum_app/atomic.py:98-150 | Yaş tek başına devralma yetkisi olmayacak. |
| Yazıcı zamanlamaları zaten var | src/lum_app/etl/hourly.py:180-317 | Alınan/kaydedilen ID ve aşama görünürlüğü tamamlanır. |
| Batch, ana manifest ve tamamlanan ID indeksi | src/lum_app/etl/run_store.py:150-289 | Devam kararında kalıcı batch kanıtı esas alınır. |

Kullanıcının mevcut testi yazmasız, dört worker ile 12 üretim ve 12 tüketim ID'sini kapsıyor. Tüketim medyanı 2,62 saniye; üretim medyanı 0,70 saniye. Bu küçük örneklem, kalıcı worker ayarı seçmek veya salt sunucu süresi ilan etmek için yeterli kabul edilmiyor.

## 4. A1: Yazmasız performans teşhisi

### 4.1 Karşılaştırma davranışı

scripts/diagnose_hourly_speed.py genişletilir. Mevcut komut ve seçenekler çalışmaya devam eder. Yeni seçenekler yalnızca tasarımdır; v0.1.21'de henüz kullanılamaz.

- Veri türü seçimi: yalnızca consumption, yalnızca production veya ikisi. Yalnızca tüketim seçiminde üretim URL'si gerekmez.
- Worker karşılaştırması: kullanıcının verdiği seviyeler sırayla çalışır; eşzamanlı ayrı benchmark başlatılmaz. Mevcut 1-20 worker ve en fazla 50 ID/veri türü sınırı korunur.
- Aynı kaynak aylık özet run_id'si ve aynı örnek ID listesi bütün seviyelerde kullanılır. Sadece seed kaydetmek yerine seçilen liste ve kaynağı da rapora yazılır.
- Karşılaştırma modunda veri türleri ayrı ölçülür. Eski karma mod korunursa onun toplam duvar süresi ayrı veri türü kapasitesi gibi sunulmaz.

İlk canlı deneme önerisi yalnızca tüketim, 50 ID ve 4/8/12 worker seviyeleridir. Seviyeler artan worker sırasıyla denenir. Bir turda hata sayısı sıfırdan büyükse sonraki seviyeler başlatılmaz; rapor durma nedenini gösterir. Yalnızca gecikme artışı otomatik ayar değişikliği yapmaz; karşılaştırma sonucunda değerlendirilir. 16/20 seviyeleri ancak ilk sonuçlar uygunsa kullanıcı tarafından seçilir.

Varsayılan önizleme kimlik doğrulamaz ve hiçbir ağ isteği göndermez. --execute olmadan canlı çalışma yapılmaz. Önizleme; ID/seviye sayısını, sayfa sınırını, transport retry ayarını ve olası kimlik yenileme tekrarını ayrı gösterir. 150 mantıksal ID işi, 150 fiziksel HTTP isteği garantisi diye sunulmaz.

İlk bağlantı dahil ölçüm ve tur sırası raporda belirtilir. Gizli ısınma istekleri gönderilmez. Önbellek ve servis yükü yanılgısını azaltmak için aynı ID listesiyle ters sırada ikinci karşılaştırma kullanıcının açık seçimiyle yapılabilir.

### 4.2 Ölçüm sözleşmesi

ApiClient'e isteğe bağlı, varsayılanda kapalı bir ölçüm alıcısı eklenir. Mevcut dönüş tipleri, sayfalama, HTTP metodu, payload, retry ve TGT davranışı değişmez. Her işçinin olayları kendi ID/sayfa bağlamıyla eşleşir; thread'ler arasında karışmaz.

| Alan grubu | Anlam ve sınır |
|---|---|
| Kimlik ve ayar | Dönem, veri türü, kaynak run_id, source_id, worker, tur sırası, sayfa boyutu ve etkin timeout/retry. |
| ID sonucu | success, empty veya error; sayfa/satır sayısı; toplam süre; güvenli hata kategorisi. Kısmi sayfalama başarı sayılmaz. |
| Aşama süreleri | TGT alma/bekleme, HTTP çağrısı, JSON çözümleme ve servis yanıtı doğrulama. |
| Yanıt boyutu | Alınan, açılmış gövdenin bayt sayısı; ağ üzerindeki sıkıştırılmış trafik miktarı değildir. |
| Başlık zamanlaması | Kütüphanenin raporladığı yanıt zamanlaması ham alan olarak saklanır; saf sunucu/SQL/TLS süresi diye adlandırılmaz. |
| Ek denemeler | Uygulama düzeyindeki kimlik yenileme çağrıları ve gözlenebilen transport retry bilgisi ayrıdır. Bilinmeyen sayı null ve açıklamayla verilir; 0 kabul edilmez. |
| Tur sonucu | Gerçek duvar süresi; başarılı, boş ve hatalı ID sayıları; başarılı ID/sn; tüm tamamlanan iş/sn; satır/sn; ortalama, p50/p90/p95/p99 ve maksimum. |

Başarılı ID/sn'nin paydası, hatalar ve boş yanıtlar dahil turun tamamının duvar süresidir. Başarısız istekleri süreden çıkararak hız yüksek gösterilmez. Yüzdelik hesabının yöntemi rapora yazılır; küçük örneklemde p99'un güvenilir bir kuyruk tahmini olmadığı belirtilir.

HTTP toplam süresinden başlık süresini çıkararak, retry/redirect ayrıştırılamadığı halde kesin indirme süresi üretilmez. Başarısız çağrıların ölçümü de finally yolunda tutulur. Ölçüm alıcısının hatası veri isteğinin sonucunu değiştirmez; raporun eksik olduğu belirtilir.

JSON raporu sürümlenir. Mevcut tek çalıştırma alanları korunur; çoklu tur sonuçları ayrı rounds alanında bulunur. Tamamlanan turdan sonra rapor atomik güncellenir; kesintide son tamamlanmış tur kaybolmaz. Yalnızca kullanıcının belirttiği rapor yolu yazılır. ETL verisi, manifesti ve checkpoint'i değişmez.

Parola, TGT, Authorization/Cookie başlıkları, tam servis adresi, yanıt gövdesi ve kişisel/kurumsal path bilgileri teşhis raporuna girmez. Source ID'ler karşılaştırma için raporda bulunur; rapor kurum dışı paylaşıma açık veri sayılmaz.

## 5. A2: Uzun çekimlerde kilit güvenliği

FileLock'un mevcut kullanım arayüzü korunur; her edinime benzersiz sahiplik kimliği eklenir. Sahiplik kontrolü ve kilit üzerindeki değişiklikler tek bir korunan işlem protokolüyle yapılır. Sadece kontrol et, sonra sil yaklaşımı yeterli kabul edilmez; yarışan edinim, geri kazanım ve çıkış yolları test edilir.

Aynı bilgisayarda sahibi yaşayan kilit, yaşı ne olursa olsun devralınmaz. Aynı bilgisayarda sahibinin sonlandığı doğrulanmış kilit güvenli geri kazanıma aday olabilir. Sürecin durumu doğrulanamıyorsa kilit korunur.

Başka bilgisayara ait, bozuk veya sahibi belirsiz kilit yalnızca eski diye otomatik kaldırılmaz. lock_stale_hours uyarı eşiği olarak korunur; tek başına yazma yetkisi vermez. Geri kazanım için ilgili kullanıcının işi sonlandırdığı doğrulanmalıdır. İlk A kapsamında uzaktaki bilgisayardan otomatik kilit devralma yoktur.

Kilit sahibinin çıkışı başkasının kilidini silemez. Kilit edinilemediğinde veya sahipliği doğrulanamadığında yeni yazma başlatılmaz; okunabilir hata döner. Yaşam sinyali/son etkinlik bilgisi eklenirse yalnızca gözlem içindir, otomatik devralma yetkisi değildir.

Bu güvence eski sürümle karışık çalışmaya genişletilmez. Ortak köke yazan ekip aynı kilit protokolünü kullanmalı; yeni sürüm devreye alınırken eski çekimler sonlandırılmalıdır. Windows ve gerçek paylaşım üzerindeki davranış ayrı kabul testidir.

## 6. A3: Kaynağa bağlı devam ve ilerleme

### 6.1 Kaynak ve devam seçimi

Yeni saatlik çekim, başlangıçta kullandığı aylık özet run_id'sini manifest parameters alanına kaydeder. Dönem, veri türü kümesi, ID sütunu/parametresi ve servis yapılandırmasının gizli değer içermeyen parmak izi de uyumluluk denetimine girer. Yeni metadata isteğe bağlıdır; eski dosyaları okumak için zorunlu hale getirilmez.

Eksikleri tamamla işlemi kilidi edindikten sonra uygun running/failed/partial adayını arar. Aynı kaynak ve ayarlarla uyumlu en yeni aday seçilir; seçilen run_id ve kaynak arayüzde açıkça gösterilir. Aday yeniden doğrulanmadan UI'daki eski bilgiye göre yazma başlatılmaz.

Devam ederken kaynak tekrar latest ile seçilmez; sabitlenmiş kaynak kullanılır. Başka kaynak sürümüne ait aynı ID, güncel veri tamamlanmış gibi atlanmaz. Tam yenileme yeni run_id açar ve eski kayıtları değiştirmez. Kataloğun genel görünür durum listesi genişletilerek bütün failed/running veriler bitmiş gibi gösterilmez; devam seçimi ayrı bir yoldur.

Eski çekimde kaynak bilgisi yoksa otomatik eşleştirme yapılmaz. Kullanıcı eski çekimin dayandığı aylık özeti açıkça seçerek bağlantıyı doğrulayabilir; bu ilişki user_confirmed_legacy olarak kaydedilir, teknik olarak ispatlanmış kaynak diye sunulmaz. Kaynak bilinmiyorsa sessizce veri birleştirme veya tam yeniden indirme yerine neden açıklanır; tam yenileme kullanıcının seçimidir.

### 6.2 Kalıcı kayıt sınırı

Tamamlanmış ID kararının dayanağı, başarıyla yayımlanmış batch manifesti ve onun işaret ettiği Parquet parçalarıdır. _completed_sources.json yalnızca hızlandırıcı indekstir. Geçerlilik denetimi dosya varlığı, okunabilir Parquet metadata'sı ve kayıtlı satır sayısıyla sınırlıdır; milyonlarca satırın tamamı belleğe alınmaz. Bu denetim bit düzeyinde içerik doğrulaması iddiası taşımaz.

Eksik/okunamayan parça içeren batch'in etkilenen ID'leri tamamlanmış sayılmaz; yeniden sorguya alınır. Manifestte yayımlanmamış yetim Parquet parçaları sorgulara otomatik katılmaz. Yalnızca bellekteki yanıtlar veya yerel staging dosyaları tamamlanma kanıtı değildir.

Gerçek boş servis sonucu, kalıcı empty outcome ile tamamlanabilir; timeout, şema hatası ve yarım sayfalama empty değildir. Hatalı ID başarıyla tekrar alınınca geçerli hata sayısı güncellenir. Devam eden çekim running durumuna alınır; önceki hata bilgisi geçmiş kaydında korunur, yeni sonuçla karışmaz. Son yazma ve ana manifest yayımı bitmeden success verilmez.

### 6.3 Arayüz ve özet rapor

Yanıtı alınan başarılı ID, boş/hatalı ID, kalıcı kaydedilen başarılı ID ve kaydedilen satır ayrı izlenir. Yazma kuyruğu, yerel Parquet süresi, ortak alana kopya, manifest ve yazıcı bekleme süreleri mevcut ölçümlerden aktarılır. Birbirine paralel aşamaların süreleri toplanıp toplam duvar süresi gibi sunulmaz.

ID sayısına bağlı güncelleme yerine yaklaşık saniyelik durum güncellemesi kullanılır. Yanıt beklenirken de son yanıttan ve son kalıcı kayıttan beri geçen süre gösterilir; ilerleme uydurulmaz. İstekler bitti / yazma sürüyor / tamamlandı durumları ayrıdır. Qt bileşenleri yalnızca UI thread'inde güncellenir; bağlantı ve yazma işi ana arayüz thread'ine taşınmaz.

## 7. Değişiklik sınırları

| Bileşen | Amaç |
|---|---|
| scripts/diagnose_hourly_speed.py | Veri türü/worker karşılaştırması, sabit örnek, güvenli rapor. |
| src/lum_app/api/client.py | Varsayılanda kapalı istek aşaması ölçümü. |
| src/lum_app/atomic.py | Sahiplik temelli kilit ve güvenli geri kazanım. |
| src/lum_app/etl/hourly.py | Kaynak sabitleme, kalıcı ilerleme ve mevcut devam mekanizması. |
| src/lum_app/etl/run_store.py | Devamda batch/indeks tutarlılığı ve durum geçişleri. |
| src/lum_app/storage/catalog.py | Kaynakla uyumlu devam adayı; eski okuma davranışını koruma. |
| src/lum_app/desktop/screens/data_management.py | Saatlik devam bağlantısı, kaynak seçimi ve durum gösterimi. |
| tests/ ve kullanım belgeleri | Aşağıdaki kabul koşulları ve kullanıcı test rehberi. |

Kilit, teşhis ve devam değişiklikleri ayrı doğrulanabilir parçalar olarak tutulur. Yeni dosya sınırları ve ayrıntılı uygulama görevleri, bu tasarımı izleyen uygulama planında belirlenir. Kaynak dosyalarını genel olarak yeniden düzenlemek kapsam dışıdır.

## 8. Doğrulama ve kabul koşulları

Bu tablo yapılacak testleri tanımlar; bu turda geçtikleri iddia edilmiyor. Testler sahte istemci/yanıt, geçici dizin ve ağ erişimini engelleyen test korumasıyla çalıştırılır. Üretim ayarları veya veri klasörü test fixture'ı olarak kullanılmaz.

| Alan | Kabul koşulu |
|---|---|
| Ağsız önizleme | --execute olmadan TGT/servis isteği yok; teşhiste ETL manifest/checkpoint değişikliği yok. |
| Karşılaştırma | Bütün worker seviyeleri aynı ID/snapshot; dataset filtresi doğru; boş örneklemde anlamlı uyarı; hata içeren turdan sonra yeni seviye başlatılmaz. |
| Telemetri | 200/empty/401/403/429/500/timeout/bozuk JSON/çoklu sayfa ayrı; eksik retry bilgisi bilinmiyor olarak işaretli; gizli veri yok. |
| Davranış korunumu | Ölçüm açık/kapalı aynı payload, sayfalama, retry/TGT sonucu; thread olayları karışmıyor. |
| Kilit | 13 saatlik yaşayan yerel sahip korunur; ölü yerel sahip güvenle kurtarılır; uzaktaki/belirsiz sahip korunur; eski sahip yeni kilidi silemez; yarışan süreçlerden en fazla biri sahip olur. |
| Devam | Doğrulanmış kalıcı ID atlanır; hatalı/eksik parça yeniden sorgulanır; yanlış dönem/dataset/kaynak reddedilir; legacy bağlantı sessizce kurulmaz. |
| Kesinti | Parquet yayımı öncesi/sonrası, batch manifesti sonrası ve ana manifest öncesi kesinti ayrı test edilir; yetim dosya görünür veri olmaz. |
| Arayüz/yazıcı | Uzun yanıt veya yazma beklemesinde durum güncellenir; kalıcı bitmeden tamamlandı denmez; hata sonrası butonlar kullanılabilir. |
| Gerileme | Mevcut onaylı sayaç/saatlik sayaç, staging, katalog ve export testleri; eski manifest okuma; tam yenilemede eski kaydı koruma. |

Önce mevcut hata davranışını gösteren test, sonra ilgili değişiklik ve gerileme testleri uygulanır. Ortamda çalıştırılamayan test açıkça raporlanır; skip veya eksik bağımlılık başarı sayılmaz. Linux'taki test, Windows/SMB ve EXE kabulünün yerine geçmez.

## 9. Kullanıcı denemesi, dağıtım ve geri dönüş

Önce A1'in yazmasız küçük örnek raporu alınır. Ardından A2/A3 için geçici test kökünde kilit, kontrollü kesinti/devam ve kalıcı satır kontrolü yapılır. Tam 83 bin ID'lik tüketim çekimi ilk kabul testi değildir. Test kökü gerçek verileri silmez veya üzerlerine yazmaz.

Worker kararı aynı kaynakta tekrarlanan başarılı ID/sn, hata oranı, gecikme, kalıcı yazma hızı ve bellek davranışıyla verilir. Kazanım tutarsızsa veya hata artıyorsa daha yüksek worker seçilmez. Ayar kullanıcı onayı olmadan kalıcılaştırılmaz.

Dağıtımda orijinal ZIP ve config.toml korunur; .venv, log, cache, Parquet ve kimlik bilgileri uygulama paketine dahil edilmez. Yalnızca geçen testler ve bilinen sınırlar bildirilir. Windows'ta üretilmeyen EXE hazır veya doğrulanmış diye sunulmaz.

Geri dönüşte önce bütün yazıcılar durdurulur. Yeni sürümde başlamış bir çekim eski kilit protokolüyle eşzamanlı sürdürülmez. Ek metadata eski okuyucuları bozmamalıdır; eski sürümün yeni kilit güvencelerini sağladığı varsayılmaz.

## 10. Bu kapsama alınmayanlar

Otomatik worker ayarlama, timeout/retry azaltarak yapay hızlanma, bütün veri deposunun yeniden yazılması, Parquet heterojen sütun şemasının değiştirilmesi, uzaktan otomatik kilit devralma ve B/C mimarileri bu tasarımın dışındadır. Yeni bir veri bütünlüğü hatası bulunursa ayrı bulgu olarak ele alınır; görmezden gelinerek tamamlandı denmez.

## 11. Sonraki inceleme

Bu belge, seçilen A yaklaşımının kapsam ve kabul sözleşmesidir. Yazılı tasarımın incelemesinden sonra uygulama planı hazırlanır; test görevleri, değişiklik sırası ve çalıştırma biçimi o planda somutlaştırılır. Bu belge yeni bir uygulama sürümü veya canlı performans sonucu değildir.

### Kaynak kimliği

Arşivin SHA-256 değeri:

`f0ad4c672c7de4d1989728c6c92d6285b7b0a327df7180ecda0318a43b5a7812`

Bu belgedeki yol ve satır referansları yukarıdaki arşive aittir. Gerçek config.toml ve kullanıcının Parquet deposu bu incelemede mevcut değildir.
