# LÜM Desktop v0.1.47 — Yeni Analiz ekranı

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın, sonra eski analiz ekranının dosyalarını silin:
Remove-Item src\lum_app\desktop\screens\analysis.py, src\lum_app\desktop\analysis_dialogs.py, src\lum_app\analysis\presets.py, tests\test_analysis_page_qt.py -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0147.txt
Remove-Item Env:QT_QPA_PLATFORM
```

GitHub'a gönderirken silinen dosyaları da gönderin:

```powershell
git add -A
git status   # 4 dosya "deleted" görünmeli
```

Programı açmak: `.\.venv\Scripts\python.exe -m lum_app.desktop.app --config config.toml`. Config değişikliği yok.

## 2. Tanı raporu

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_analysis.py --config config.toml --run
```

Ortak klasöre bir şey yazmaz. Gösterdikleri: tablo başına görünen/gizli/tanımsız alan sayısı, her ortak alanın hangi tabloda bağlı olduğu (ve o dönemde sütunun gerçekten bulunup bulunmadığı), üç örnek raporun uyarıları, `--run` ile satır sayısı ve süresi (yalnız aylık tablolar). Çıktıyı paylaşın.

## 3. Ekran

```
┌ Alanlar [ara…] ─────┐┌ Dönem: [2026-11 ▾]      [ƒ Hesaplanan alan…] [Çalıştır] [İptal] [Yeni] [Dışa aktar ▾] ┐
│ ★ Ortak alanlar     ││ Satırlar: [★ Sayaç okuyan kurum]                                                     │
│   ⏱ Dönem           ││ Sütunlar: [ ]                                                                          │
│   ▦ Sayaç           ││ Değerler: [Σ Tüketim (Ekran 1 · Aylık Tüketim) → MWh] [Σ Kayıplı Çekiş (Ekran 2 …)]  │
│   …                 ││ Filtre:   [Okuma tipi eşittir Uzaktan (yalnız Ekran 2 …)]                              │
│ ▸ Ekran 1 · Aylık … ││ ⚠ uyarılar burada                                                                    │
│ ▸ Ekran 2 · Onaylı …││  sonuç tablosu (500'er satır; Önceki / Sonraki)                                       │
└─────────────────────┘└─────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Alan eklemek:** çift tıklayın (ölçüler Değerler'e, diğerleri Satırlar'a) ya da rafa sürükleyin. Sağ tık: *Satırlara / Sütunlara / Değerlere / Filtreye ekle*.
- **Çip ayarları (çipe sağ tık):** değerlerde *Toplama* (toplam, ortalama, en küçük/büyük, satır sayısı, farklı sayısı), *Birim* (kWh/MWh…), *Bu değere filtre…*; zaman alanlarında *Zaman kademesi*; her çipte *Kaldır*.
- **Dönem:** listeden bir veya birden çok dönem işaretleyin; bütün tablolara uygulanır.
- **Çalışma:** raf değişince rapor kendiliğinden çalışır. Saatlik tablolar (Ekran 4/5/6) büyük olduğu için otomatik çalışmaz; **Çalıştır**'a basın, gerekirse **İptal**.
- **Yeni:** rafları boşaltır (dönem kalır). *Raporu kaydetme ve grafik v0.1.48'de gelecek.*

## 4. Tablolar nasıl birleşir

Farklı tablolardan değer seçtiğinizde ayrıca birleştirme yapmazsınız. Her tablo Satırlar'daki alan düzeyinde **ayrı** özetlenir, sonra yan yana konur. Bu yüzden satırlar çoğalmaz; toplamlar her tablonun kendi toplamıdır.

- Tablolar yalnız **ortak alan** (★) üzerinden birleşir. Bir tablonun kendi alanını (ör. Ekran 2 "Bölge") Satırlar'a koyarsanız, o alanı taşımayan tabloların değerleri boş kalır ve uyarı çıkar: *"… 'Bölge' ile kırılamaz; ortak alan değil"*.
- Ortak alan filtresi bütün tablolara uygulanır; bir tablonun kendi alanına konan filtre yalnız o tabloya ("yalnız …").
- Uyarı satırı ayrıca şunları söyler: birim karışıklığı (kWh ile MWh), bir tabloda seçili dönemde veri olmaması, bağlı sütunun o dönemde bulunmaması.
- Eşleşmeyen değerler boş görünür. Bir ortak alan değeri boş olan satırlar **(boş)** satırında toplanır.

## 5. Örnekler

**a) Okuyan kurum bazında LÜM tüketim ve onaylı kayıplı çekiş**
1. ★ *Sayaç okuyan kurum* → Satırlar.
2. Ekran 1 · Aylık Tüketim → *Tüketim* → Değerler; çipe sağ tık → Birim → MWh.
3. Ekran 2 · Onaylı Sayaç → *Kayıplı Çekiş* → Değerler.
4. Hesaplanan alan → Özet düzeyi → `[Σ Tüketim (Ekran 1 · Aylık Tüketim) → MWh] - [Σ Kayıplı Çekiş (Ekran 2 · Onaylı Sayaç (ham))]` (Formül penceresi değer adlarını listeler; kopyalayıp kullanın.)

**b) LÜM üretimde olup onaylı sayaçta olmayan sayaçlar**
1. ★ *Sayaç* (veya ★ *EIC*) → Satırlar.
2. Ekran 1 · Aylık Üretim → *Üretim* → Değerler.
3. Ekran 2 · Onaylı Sayaç → *Sayaç* → Değerler (farklı sayısı).
4. Onaylı değer çipine sağ tık → *Bu değere filtre…* → **boş**. Kalan satırlar sizin aradığınız sayaçlar; üretimi 0 olmayanlar incelenecekler.

**c) Kurum bazında sayaç ve VKN sayısı, dönem dönem**
1. ★ *Sayaç okuyan kurum* → Satırlar; ★ *Dönem* → Sütunlar.
2. Ekran 1 · Aylık Üretim → *Sayaç* → Değerler (farklı sayısı). Dönem dönem değişim yan yana görünür.

## 6. Henüz yok (v0.1.48)

- Rapor kaydetme / açma, grafik.
- **Sayaç kartı:** Ekran 4/5 gibi tabloları, Ekran 1'deki dönemlik kurum/perakende/VKN bilgisiyle kırmak. Bu sürümde saatlik tabloyu kurum bazında yalnızca o tabloda kurum sütunu bağlıysa kırabilirsiniz.
- Filtrede değer listesinden seçme (şimdilik değerleri virgülle yazarsınız).
