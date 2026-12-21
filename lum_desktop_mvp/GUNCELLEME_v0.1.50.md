# LÜM Desktop v0.1.50: Yerel önbellek, onaylı sayaçla risk, arazi/çatı kapsamı

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0150.txt
Remove-Item Env:QT_QPA_PLATFORM
```

Config değişikliği zorunlu değil. Yerel önbellek varsayılan olarak açık ve en fazla 20 GB tutar. Değiştirmek için `config.toml` dosyanızın `[desktop]` bölümüne şunları ekleyin:

```toml
mirror_enabled = true
mirror_max_gb = 20.0
```

Önbellek, `local_cache_dir` altındaki `mirror` klasörüne yazılır. Diskte bu kadar boş yer olsun.

## 2. İlk deneme: tanı + yerel önbellek

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_risk.py --config config.toml --run --mirror
```

- `--mirror` önce 2026-11'in çekimlerini bu bilgisayara kopyalar. Ölçümünüze göre bu yaklaşık 3–5 dakika sürer. "… yerele alındı: N sn" satırı çıkar.
- Sonraki adımlar yerel kopyadan okur: Ekran 4 satır sayısı, değişken tablosu ve kontroller dakikalar değil saniyeler sürmeli.
- İkinci çalıştırmada kopyalama atlanır.

Çıktıyı paylaşın. İsterseniz ardından `scripts\diagnose_read_speed.py --config config.toml --timeout-min 3` komutunu da çalıştırın. Bu komut her tablo için "yerelde: x/y dosya" satırını yazar.

## 3. Yerel önbellek penceresi

Durum çubuğunun sağındaki **Yerel önbellek…** düğmesiyle açılır.
- Kullanım: çekim sayısı, dosya sayısı, GB.
- **Seçili dönemleri yerele al:** dönemleri ve tabloları (Ekran 4, Ekran 5, Ekran 1, Ekran 2) seçin. Büyük analizden önce, örneğin akşamdan, birkaç ayı yerele alabilirsiniz. İptal edilirse sonraki seferde kaldığı yerden devam eder.
- **Önbelleği temizle:** bütün yerel kopyaları siler. Ortak klasördeki veri etkilenmez.

Kendiliğinden işleyenler:
- Risk Analizi her dönemden önce gerekli çekimleri yerele alır; ilerleme çubuğunda "yerele alınıyor 84/257 MB" görünür.
- Analiz ekranı her rapordan önce aynı şeyi yapar. Bir raporun ilk çalıştırması bu yüzden biraz uzun sürer; sonrakiler hızlıdır.
- Yeni bir çekim (devam ya da baştan çekim) ilk kullanıldığında ayrıca kopyalanır.
- Önbellek 20 GB'ı aşarsa, en uzun süredir kullanılmayan çekimlerin kopyaları silinir.

## 4. Risk Analizi: yeni seçenekler

**Kaynak**
- *LÜM saatlik (Ekran 4)*: önceki sürümdeki hesap.
- *Onaylı sayaç saatlik (Ekran 5)*: üretimde **kayıplı veriş**, tüketimde **kayıplı çekiş** kullanılır. Değerler MWh'tan kWh'a çevrilir, bu yüzden eşikler aynı kalır.
  - Güç, VKN, grup, kurum ve kaynak türü LÜM'den (Ekran 1) aynı EIC ve aynı dönemle alınır.
  - Yalnız 40Z'li sayaçlar kullanıldığı için Üretim kapsamı kendiliğinden "Yalnız çatı" olur.
  - Onaylıda olup LÜM'de hiç olmayan EIC'lerin sayısı Excel'in Genel Özet sayfasında "Atlanan (onaylı_lümde_yok)" satırında yer alır.
  - Bu kaynak için ilgili dönemde **Ekran 5'in çekilmiş olması** gerekir. 2026-11 için şu an Ekran 5 çekimi yok.

**Üretim kapsamı**: *Tümü* / *Yalnız arazi (tesisat no'lu)* / *Yalnız çatı (40Z)*.
- Arazi tesisleri gölgelenmediği için profilleri daha temiz, çatı tesisleri farklı davranır. Bu yüzden akran karşılaştırması iki sınıfı **hiçbir zaman karıştırmaz**, "Tümü" seçiliyken bile.
- Listede ve Excel'de "Tesis Sınıfı" sütunu (arazi/çatı) bulunur.
- Kapsam yalnız üretim tesislerine uygulanır; tüketim tesisleri her zaman dahildir.

Excel'in Genel Özet sayfası veri kaynağını, kapsamı ve aylık karşılaştırmanın kaynağını yazar.

## 5. Sırada (v0.1.51)

- Usulsüzlük karşılaştırması (K5): usulsüz VKN + Grup'ların sayaçlarının usulsüzlüğe kadarki saatlik davranışı ve buna benzeyen kayıtsız sayaçlar. Ekran 5 verisi gerekir.
- Isolation Forest (K6).
- Excel'in Usulsüzlük Karşılaştırması ve Model İstatistikleri sayfaları.
