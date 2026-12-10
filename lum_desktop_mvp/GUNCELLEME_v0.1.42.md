# LÜM v0.1.42 — 7 Analiz ve Raporlama (D2a)

08.12.2026 · Pencere başlığı: **LÜM Desktop v0.1.42**

## Ekranın mantığı
Soldaki menüde **7 Analiz ve Raporlama**. Üstteki sekmeler sırayla uygulanır:

1. **Kaynak** — veri kaynağı (1, 2, 4, 5, 6 numaralı ekranların verileri veya
   "1+2 Birleşik") ve dönemler. Birden çok dönem seçilirse alt alta eklenir.
   Saatlik kaynaklarda 4–6. ekranlardaki "güncel görünüm" kuralı geçerlidir
   (aynı kaynağın en yeni çekimi).
2. **Hesaplanan Sütunlar** — formülle yeni sütunlar. Sırayla hesaplanır;
   sonraki formül öncekini kullanabilir.
3. **Satır Filtresi** — bir koşul formülü; yalnız sağlayan satırlar kalır.
4. **Özet / Pivot** — Grupla (satırlar), Ölçüler (Toplam, Ortalama, Min.,
   Maks., Sayı, Ayrık sayı, Medyan, Std. sapma, Satır sayısı), isteğe bağlı
   **Sütunlara yay** (en fazla 60 farklı değer) ve **özet sonrası formüller**
   (ör. iki toplamın oranı).

**▶ Çalıştır** sonucu bir kez hesaplar ve bilgisayarınıza yazar; alttaki
tabloda sayfalanır, başlığa tıklayarak sıralanır, filtre satırıyla süzülür
("Sonucu Sorgula"). **İptal** hesaplamayı durdurur. Dışa aktarma: **Excel**,
**CSV**, **Parquet** (milyonlarca satır için CSV/Parquet). **Kaydet…** analizi
kişisel ya da ortak klasörde paylaşılan olarak saklar (yalnız tanım); **Aç…**
kayıtlı analizi yükler.

## Formül yazımı (Türkçe Excel gibi)
- Sütun: `[Okuma Tipi]` · metin: `"Saatlik"` · ondalık: `1,5` · ayraç: `;`
- İşleçler: `+ - * / ^ &` ve `= <> < <= > >=` · `DOĞRU` / `YANLIŞ`
- Sıfıra bölme ve sayıya çevrilemeyen değer **boş** verir (hata değil).
- Metin karşılaştırması büyük/küçük harf ve İ/I duyarsızdır.
- Zaman işlevleri İstanbul saatine göre çalışır (`+03:00` ve `Z` biçimleri).
- Formül düzenleyicide sütunlara/işlevlere çift tıklayarak ekleyin; **Doğrula**
  hatayı Türkçe ve konumuyla gösterir.

| Amaç | Örnek |
|---|---|
| Kayıp oranı | `EĞER([Üretim] > 0; [Kayıp] / [Üretim]; 0)` |
| İstanbul saati / gün | `SAAT([tarih])`, `TARİH([tarih])`, `HAFTANINGÜNÜ([tarih])` |
| Metinde arama | `İÇERİR([Okuma Tipi]; "saat")` |
| Sayacın kendi ortalamasından sapma | `ZSKOR([Üretim]; [meterId])` |
| Aykırı saatleri bulma (filtre) | `MUTLAK(ZSKOR([Üretim]; [meterId])) > 3` |
| Önceki saate göre fark | `[Üretim] - ÖNCEKİ([Üretim]; [tarih]; [meterId])` |
| Sayacın aylık toplamına oran | `[Üretim] / GRUPTOPLAM([Üretim]; [meterId])` |
| Metin sayıyı sayıya çevirme | `SAYIYAÇEVİR([miktar])` |

Grup işlevleri (ZSKOR, GRUP…) **filtreden önceki** tüm satırlar üzerinden
hesaplanır; böylece "aykırı olanları göster" filtresi doğru çalışır.

## Kurulum
ZIP'teki `lum_desktop_mvp` klasörünü proje klasörünüzle birleştirin.

## Doğrulama
1. Testler:
```powershell
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0142.txt
Remove-Item Env:QT_QPA_PLATFORM
```
2. **Sütun listesi (4+5 birleştirmesi için gerekli):**
```powershell
.\.venv\Scripts\python.exe scripts\dump_lum_schemas.py --config config.toml
```
Salt okunur; veri değeri yazmaz (yalnız zaman sütunları için tek bir örnek
biçim). Çıktı `lum_health_reports\lum_schemas_*.txt`.
3. Uygulamada **7 Analiz ve Raporlama** → bir saatlik kaynak ve bir dönem →
   bir hesaplanan sütun (ör. `SAAT([…])`) → Özet'te bir gruplama + "Toplam"
   ölçüsü → Çalıştır. Hesap süresini ve satır sayısını not edin.
4. Aynı kaynakta aykırı değer filtresi: Satır Filtresi'ne
   `MUTLAK(ZSKOR([<değer sütunu>]; [<sayaç sütunu>])) > 3` → Çalıştır.
5. Sonucu CSV'ye ve Parquet'e aktarın; bir analizi paylaşılan olarak kaydedip
   **Aç…** ile tekrar yükleyin.
