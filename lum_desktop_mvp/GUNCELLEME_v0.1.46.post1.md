# LÜM Desktop v0.1.46.post1 — Kurulum ve yapılacaklar

## Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın (dosyaların üzerine yazılsın)
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0146post1.txt
Remove-Item Env:QT_QPA_PLATFORM
```

Beklenen: hata yok (sertifika testleri artık geçer ya da nedeniyle atlanır).

## GitHub'daki iki eski dosya

`v46` push'unda eski sözlük ekranının iki dosyası depoda kalmış. Bir kez silin:

```powershell
git rm --ignore-unmatch src/lum_app/desktop/screens/column_dictionary.py tests/test_column_dictionary_page_qt.py
```

## Veri Modeli'nde yapılacaklar

Kayıtlı tanımlar öneri değişince kendiliğinden değişmez. Şu üç yeri elle güncelleyin:

1. **version** (tüm tablolarda): Rol **Zaman**, Anlamsal tür **Dönem**, Toplama **yok**.
2. **Ekran 1 Aylık Üretim → uniqueId** ve **Ekran 4 Saatlik Üretim → uniqueId**: ortak alan hücresine çift tıklayın → alan **EIC**, parça **0**, kural **EIC (yalnız 40 ile başlayan)**.
3. **Onaylı Sayaç kayıt redleri → uniqueId/eic**: aynı bağ.

Kaydet, sonra tanı raporu:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_data_model.py --config config.toml
```

Raporun yeni "Öneriden farklı sütunlar" bölümü, kayıtlı tanımlarınızın önerilerden nerede ayrıldığını tek tek gösterir.

**Ekip:** Bu kuralı kullanan bir tanım kaydedildikten sonra sözlüğü herkes v0.1.46.post1 ile düzenlemeli; v0.1.46 yeni kuralı tanımaz.
