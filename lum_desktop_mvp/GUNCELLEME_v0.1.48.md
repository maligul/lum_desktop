# LÜM Desktop v0.1.48 — Kayıtlı raporlar, grafik, sayaç kartı

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0148.txt
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe scripts\diagnose_analysis.py --config config.toml --run
```

Silinecek dosya yok, config değişikliği yok. Tanı çıktısını paylaşın.

## 2. Kayıtlı raporlar

**Raporlar ▾ → Kaydet**: ilk kayıtta ad ve yer sorulur — *Kişisel* (yalnız bu bilgisayar) veya *Ortak klasör* (ekip görür). Sonraki **Kaydet** aynı yere yazar; **Farklı kaydet…** yeni ad/yer sorar.

- Ortak bir raporun üzerine yalnız sahibi yazabilir ve yalnız sahibi silebilir; başkası aynı adla kaydetmek isterse "farklı bir ad verin" uyarısı çıkar.
- Rapor dosyasında veri yoktur; açıldığında seçili dönemler için yeniden hesaplanır.
- Bir alan sözlükten kalktıysa rapor yine açılır, o alan raftan çıkar ve sarı satırda "… artık yok; raftan çıkarıldı" yazar.

## 3. Grafik

Sonuç tablosunun yanında **Grafik** sekmesi. *Grafik türü*: Sütun / Çizgi. Yatay eksen Satırlar'daki alan(lar) (adı varsa adı), seriler sayısal değer sütunları. Büyük sonuçlarda ilk 500 değer ve 12 seri çizilir (not düşülür). **Dışa aktar → Grafiği PNG kaydet…**. Grafik türü rapora kaydedilir.

## 4. Sayaç kartı

Bir tablo okuyan kurum, perakende şirket, tesis grubu, VKN, tesis tipi gibi bir bilgiyi kendisi taşımıyorsa (ör. Ekran 2'de tesis grubu, Ekran 5/6'da okuyan kurum), bu sürümde o bilgiyi **aynı dönemin Ekran 1 kaydından** alır. Tablo bilgiyi kendisi taşıyorsa kendi değeri kullanılır.

- Örnek: ★ *Sayaç okuyan kurum* → Satırlar; Ekran 5 · Onaylı Sayaç Saatlik → bir ölçü → Değerler (Çalıştır). Uyarı satırında "… 'Sayaç okuyan kurum' sayaç kartından (Ekran 1 · Aylık Tüketim)" yazar.
- Eşleşme sayaç kimliğiyle, tabloda yoksa EIC ile; dönem her zaman tablonun kendi dönemidir (devirler doğru ayda sayılır).
- Bir sayacın aynı dönemde Ekran 1'de iki farklı değeri varsa (veri hatası) en küçüğü alınır, satırlar çoğalmaz, uyarı sayıyı verir: "Sayaç kartı: N sayaçta dönem içinde birden fazla … değeri".
- Kaynak tablolar ve sırası: **Veri Modeli → ★ Ortak alanlar → Sayaç kartı…** (varsayılan: önce Aylık Tüketim, sonra Aylık Üretim; perakende yalnız tüketimde var).
- Saatlik analizde perakende şirketin ay içi değişimi (Ekran 2 geçerlilik aralığı) henüz dikkate alınmıyor; aylık değer kullanılıyor.

## 5. Küçük eklemeler

- **Filtre penceresi → Değerleri getir**: alanın değerlerinden en fazla 500'ü listelenir; seçtikleriniz filtreye yazılır (birden fazla seçilirse işlem "şunlardan biri" olur).
- **Sıralama:** sonuç tablosunda sütun başlığına tıklayın; ikinci tık ters sıralar.
- Birim dönüştürülen değerin sütun adında birim görünür ("… → MWh").
