# LÜM Desktop v0.1.51: Risk Analizi Faz 2 (usulsüzlük benzerliği, Isolation Forest, Excel 6 sayfa)

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın
.\.venv\Scripts\python.exe -m pip install "scikit-learn>=1.7,<2" "openpyxl>=3.1,<4"
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0151.txt
Remove-Item Env:QT_QPA_PLATFORM
```

**Yeni bağımlılıklar:**
- `scikit-learn`, Isolation Forest (K6) için gerekiyor. Kurulu değilse uygulama yine çalışır; K6 atlanır ve "Isolation Forest kullanılamıyor (scikit-learn yok)" yazar.
- `openpyxl` zaten kullanılıyordu ama bağımlılık listesinde yoktu; artık var.

EXE paketi (`scripts\build_windows.py`) ikisini de içine alır. Paket yaklaşık 30–40 MB büyür.

**Config:** değişiklik zorunlu değil.
- `[risk]` bölümünde `region_columns = [...]` satırı varsa olduğu gibi okunur; listenin son elemanı şehir sütunu sayılır. İsterseniz bu satırın yerine `city_column = 'city.value'` yazabilirsiniz.
- K5/K6 ayarları ve ağırlıkları `config.example.toml` dosyasındaki `[risk]` bölümünde açıklamalı olarak duruyor (varsayılanlar: K5 = 3, K6 = 2).

## 2. "Bölge" kavramı düzeltildi

- Uygulamada **bölge = sayaç okuyan kurum (dağıtım bölgesi)** anlamına geliyor. Listede ve Excel'de bu sütunun başlığı artık "Okuyan Kurum (Dağıtım Bölgesi)".
- Ekran 2'deki `region` alanı her kayıtta "TR1" olduğu için hiçbir yerde kullanılmıyor ve gösterilmiyor. Önceki sürümde akran grubunun "bölge" düzeyi bu yüzden hiçbir şeyi ayırmıyordu.
- Akran grubunun coğrafi alt düzeyi artık **şehir**:
  - Üretim: kurum × kaynak × sınıf × şehir → kurum × kaynak × sınıf → kaynak × sınıf.
  - Tüketim: kurum × şehir → kurum → tümü.
  - Bir grupta yeterli tesis yoksa (en az 10) bir üst gruba geçilir. Neden cümlesi kullanılan grubu yazar, örneğin "kurum 10 · Güneş · çatı · İzmir".
  - Şehri bilinmeyen tesisler "(şehir yok)" grubunda toplanır.

## 3. İlk deneme: tanı

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_risk.py --config config.toml --run --mirror
```

Yeni bölümler:

- **Aylık veri kapsaması (son 13 ay)**: her ay için Ekran 1 / Ekran 4 / Ekran 5 çekilmiş mi (✓ / –) ve Ekran 1 · Usulsüzlük kayıt sayısı. Hangi ayların eksik olduğunu buradan görürsünüz.
- `--run` ile şu satırlar da gelir:
  - **K5 geçmiş aylar**: seçilen dönemden önceki 3 ay. Ekran 4'ü olan aylar için değişkenler hesaplanır (✓ ve süre), olmayanlar "–" ile işaretlenir.
  - **Usulsüzlük kaydı**: kayıt sayısı; tesisi bulunamayan kayıt (VKN+Grup'un sayaçları analizde yok); usulsüz tesis-ay sayısı.
  - **K5 Usulsüzlük benzerliği**: bulgu sayısı, süre, "anlamlı değişim gösteren usulsüz örnek" sayısı (tür başına) ve atlananlar:
    - *öncesi_yok*: usulsüzlük ayından önce verisi olmayan usulsüz sayaç.
    - *anlamsız_değişim*: usulsüz sayaç değişim göstermemiş.
    - *yetersiz_örnek*: 5'ten az örnek olduğu için K5 skor üretmedi.
  - **K6 Isolation Forest**: bulgu sayısı ve süre. Her model için: satır sayısı, bulgu sayısı, genel modelle skorlanan küçük gruplar, kullanılan değişkenler.

Çıktıyı paylaşın. Özellikle "Aylık veri kapsaması" bölümü, K5'in kaç örnekle öğrenebileceğini gösterir.

## 4. Risk Analizi'nde yenilikler

**Geçmiş aylar:**
- K5 açıksa (ağırlığı > 0), seçilen dönemlerden önceki 3 ayın değişkenleri de hesaplanır. Ekran 4'ü olan aylar için yapılır; ilerleme çubuğunda "geçmiş ay değişkenleri (K5)" görünür.
- Bu aylar **skorlanmaz**, yalnız "öncesi" olarak kullanılır.
- Ekran 4'ü olmayan geçmiş aylar Genel Özet'te "Atlanan (geçmiş_ay_yok)" satırında listelenir.
- Tüketim bir ayı yerelde yaklaşık 3 dk sürdüğü için çalıştırma uzar. İstemezseniz K5 ağırlığını 0 yapın.

**Yeni değişken (önceki aya oran):** Ekran 1'de bu ayın toplamının bir önceki ayın toplamına oranı. K6 modelinde kullanılır.

**K5 Usulsüzlük benzerliği:**
1. Ekran 1 · Usulsüzlük kayıtlarındaki VKN + Grup No'nun sayaçları bulunur. Kayıtta sayaç (EIC veya tesisat no) varsa doğrudan o sayaç alınır.
2. Usulsüz sayacın kayıt ayındaki davranışı, önceki aylarının ortalamasıyla karşılaştırılır. Karşılaştırılanlar: ortalama saatlik değer, tepe, sıfır saat oranı, gece payı, değişkenlik.
3. Kaydı olmayan her sayacın aynı karşılaştırması usulsüzlerinkiyle kıyaslanır. Değişimi en yakın 5 usulsüz örneğe yeterince benzeyen sayaç işaretlenir. Benzerlik 0,8 ve üstüyse işaretlenir; bu eşikte skor 0,5'tir.
4. Neden cümlesi en yakın usulsüz kaydı ve değişimin kendisini yazar. Örnek: "Usulsüz gruplara benzer değişim (en yakın: VKN 1111111102/3, Kaçak, 2026-11): gece payı +5,0 puan, ortalama saatlik %-48".

Kısıtlar:
- Usulsüz sayaçların kendisi hiçbir zaman "benzer" olarak işaretlenmez; karşılaştırma sayfasında yer alırlar.
- Bir türde 5'ten az usulsüz örnek varsa K5 o tür için skor üretmez ve "yetersiz örnek" der.
- Hiç değişim göstermeyen sayaçlar karşılaştırılmaz. Aksi halde değişmeyen her sayaç, değişmeyen her usulsüz sayaca "benzer" çıkardı.

**K6 Isolation Forest:**
- Tür × kaynak × sınıf başına bir model kurulur (örneğin Güneş · çatı); tüketim için tek model vardır.
- 200'den az tesis-ayı olan gruplar (örneğin Biyokütle) "Üretim · arazi (genel)" modeliyle skorlanır.
- Her modelde en aykırı %2 işaretlenir.
- Neden cümlesi sapmanın en büyük olduğu 3 değişkeni yazar. Örnek: "Model (Güneş · çatı, 31.204 tesis-ay): gece payı z=+6,2, sıfır saat z=+4,1, kapasite faktörü z=-3,8".
- Aynı veriyle her çalıştırma aynı sonucu verir.
- Tesislerin çoğunda eksik olan bir değişken (örneğin tek ay çekildiyse "önceki aya oran") o modelden çıkarılır. Modelde kalan bir değişkeni eksik olan tesis atlanır ve sayılır; eksik değer 0 ile doldurulmaz.

**Risk skoru:** K5 ve K6 bir tesisin skoruna yalnız o türde gerçekten çalıştılarsa girer. Örneğin scikit-learn yoksa ya da usulsüz örnek azsa, bu kontroller paydaya eklenmez ve diğer skorları düşürmez.

**Yeni sekme ve Excel sayfaları:**
- **Usulsüzlük karşılaştırması** sekmesi ve aynı adlı Excel sayfası (ister §9, §16), tür başına:
  - usulsüz tesis sayısı; bunlardan herhangi bir kontrolde ve K6'da bulgulu olanlar
  - usulsüzlerin ve diğerlerinin ortalama riski
  - bulgulu ama kaydı olmayan tesis sayısı
  - Yüksek + Çok Yüksek seviyedeki tesis sayısı ve bunlardan usulsüz olanlar
  - ilk %1, %5 ve %10'luk risk diliminde yakalama oranı
  - altında, her usulsüz tesis için risk, seviye, risk sırası ve tetiklenen kontroller.
- **Model İstatistikleri** sayfası: her kontrolün bulgu sayısı, K6 modelleri, K5/K6 atlananları ve ayarlar.
- Excel artık 7 sayfadır: Genel Özet + ister dokümanının 6 sayfası.

## 5. Sırada (v0.1.52)

**Güneş baz profili:**
- Arazi tipi (tesisat no'lu) güneş santralleri, ay ve şehir bazında kW başına saatlik "baz profil" olarak alınacak.
- Her güneş tesisinin bu profilden sapması (şekil ve seviye) ölçülecek.
- Sapmalar dağıtım şirketi / sayaç okuyan kurum bazında raporlanacak.
