# LÜM Desktop v0.1.53: Güneş baz profili (K10), ayarlanabilir eşikler, sapma filtresi

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın (yeni paket yok)
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0153.txt
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe scripts\diagnose_risk.py --config config.toml --run --mirror
```

**Config:** değişiklik zorunlu değil. `config.toml` dosyanızda `[risk.weights]` bölümü varsa `K10 = 2` satırını ekleyin; eklemezseniz varsayılan 2 kullanılır. Yeni ayarların açıklamaları `config.example.toml` dosyasındadır.

## 2. K10 Güneş baz profili

İsteğiniz: arazi tipi santrallerin üretimini kapasite faktörüyle baz profil olarak almak, bu profili sayaç okuyan kurum bazında tüm güneş santrallerine uygulamak ve sapanları ayırmak.

**Hesap:**
1. Her güneş santralinin her saati için kapasite faktörü hesaplanır: saatlik üretim (kWh) ÷ kurulu güç (kW).
2. **Baz profil:** her sayaç okuyan kurum için, **o gün o saatte** kurumun arazi tipi güneş santrallerinin ortanca kapasite faktörü. Bulutlu bir günde bütün santraller birlikte düştüğü için bu, sapma sayılmaz.
3. Kurumda 5'ten az arazi santrali varsa (`k10_min_reference`) Türkiye genelindeki arazi santrallerinin profili kullanılır. Neden cümlesi bunu yazar.
4. Her güneş santrali (çatı ve arazi) kendi kurumunun profiliyle karşılaştırılır. Yalnız gündüz saatleri sayılır, yani referans kapasite faktörünün 0,05'in üstünde olduğu saatler.

**Her santral için iki sayı:**
- **Seviye:** santralin üretimi ÷ profile göre beklenen üretim. 0,58 değeri "%42 altında" demektir.
- **Biçim benzerliği:** santralin saatlik eğrisinin profille ne kadar aynı hareket ettiği (korelasyon, 0–1). Örneğin üretimin öğlen yerine sabah ya da akşam olması bu değeri düşürür.

**Bulgu:**
- Seviye %30'dan fazla saparsa, **altında ya da üstünde** (`k10_min_deviation`).
- Biçim benzerliği 0,70'in altındaysa (`k10_min_correlation`).
- Skor eşikte 0,5, eşiğin iki katında 1,0.
- Örnek neden: "Kurum baz profiline göre (arazi 23 santral): seviye %-42, saatlik biçim benzerliği 0,61".

K10 yalnız baz değeri olan güneş santrallerinin risk skoruna girer.

**Kurum özeti:** yeni "Güneş baz profili (kurum)" sekmesi ve Excel'de "Güneş Baz Profili" sayfası. Her sayaç okuyan kurum × sınıf (çatı/arazi) için:
- referans (kurum ya da Türkiye geneli),
- santral sayısı,
- sapan santral sayısı ve payı,
- altında / üstünde kalan,
- biçimi farklı olan,
- ortanca seviye.

## 3. Eşikleri ayarlamak (Ayarlar… penceresi)

Pencere bölümlere ayrıldı. Oranlar % olarak gösterilir. Yeni alanlar:

| Bölüm | Alan | Varsayılan |
|---|---|---|
| K2 / K4 | Akran sapması en az (%) / Grup içi sapma en az (%) | 0 = yalnız z eşiği |
| K9 | Güç aşımı payı (%), güç üstü en az saat, tavan en az saat | %2 · 3 saat · 10 saat |
| K10 | Baz profilden sapma en az (%), biçim benzerliği alt sınırı, kurum profili için en az arazi santral | %30 · 0,70 · 5 |
| K5 / K6 | Benzerlik eşiği, en az usulsüz örnek, aykırı payı (%), model için en az satır | 0,8 · 5 · %2 · 200 |

**K2 / K4'te en az sapma nasıl çalışır:** z eşiği ile birlikte uygulanır. Örneğin %15 yazarsanız, akran ortancasından %15'ten az sapan tesis z değeri yüksek olsa da bulgu sayılmaz.

Eşikler bir sonraki çalıştırmada geçerli olur. Ağırlıklar ise "Ağırlıklarla yeniden skorla" ile anında değişir.

## 4. Listeyi sapma oranına göre süzmek (anında)

Tesis risk listesinin üstünde, arama kutusunun yanında iki yeni alan var: **Kontrol** (Tümü / K2 / K4 / K9 / K10) ve **En az sapma (%)**.

Örnekler:
- **"K2" ve %30:** Bulgular sekmesi yalnız akran ortancasından en az %30 sapan K2 bulgularını gösterir. Risk listesi de bu bulgusu olan tesislere iner.
- **"K9" ve %50:** sözleşme ya da kurulu gücü en az %50 aşan bulgular kalır.

Yeniden çalıştırma gerekmez. v0.1.53'ten önceki sonuçlarda sapma değeri olmadığı için filtre kapalıdır.

## 5. Tanıda yeni satırlar

- **K10 baz profili:** güneş santrali sayısı, kaçının kurum ve kaçının Türkiye geneli profiliyle karşılaştırıldığı, toplam arazi santral sayısı, ortanca seviye ve ortanca biçim benzerliği.
- **Kurum profili olanlar:** kurum profili olan kurumlar ve arazi santral sayıları.
- **"K10 Güneş baz profili: … bulgu · ayrım:"** satırı, seviye sapmasından gelen bulgularla yalnız biçim farkından gelenleri ayırır.

Arazi santralleri post4'ten beri analize giriyor. Kurum profili olan kurum sayısı bu satırlarda görünecek. Çoğu kurumda arazi santrali azsa Türkiye geneli profil devreye girer.
