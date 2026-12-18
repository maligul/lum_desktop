# LÜM Desktop v0.1.46.post2 — Kurulum ve onarım

## Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0146post2.txt
Remove-Item Env:QT_QPA_PLATFORM
```

## Tekerlekle bozulan tanımları onarma

1. Tanı raporunu alın; **Öneriden farklı sütunlar** ve **Şüpheli tanımlar** bölümleri düzeltilecek satırları gösterir:
   ```powershell
   .\.venv\Scripts\python.exe scripts\diagnose_data_model.py --config config.toml
   ```
2. Veri Modeli'nde ilgili tabloyu açın. Öneriye dönmesini istediğiniz satırları seçin (Ctrl ile çoklu seçim).
3. **Tanımı kaldır** → **Önerileri kabul et** → **Kaydet**. Durum sütunu önce "kaldırılacak", sonra "değişti" olur.
4. Bilerek değiştirdiğiniz satırlara (ör. "Üretim Kurulu Güç", kW birimi) dokunmayın.
5. Raporu yeniden alıp gönderin.
