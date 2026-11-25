LUM Desktop v0.1.33 / Performans ve Donma Teshis Paketi - asama 1

Bu ZIP mevcut uygulamayi DEGISTIRMEZ. Iki yeni scripts/*.py ve
iki ek tests/*.py, ayrica docs/*.md icerir.

Kurulum: ZIP icerigini lum_desktop_mvp klasorune acin.
Mevcut config.toml, .venv, src ve ortak LUM_DB degismemelidir.

Ilk PowerShell komutu:

.\.venv\Scripts\python.exe scripts\diagnose_lum_health.py --config .\config.toml --period 2026-10 --run-id r-20261111T161353-8afdc0b6 --include-parquet-errors --probe-timeout 30 --output-dir .\lum_health_reports\baseline

Yalnizca Windows'taki yerel rapor klasorunde
  lum_health_report.md
  lum_health_report.json
olusur. Kurum verisi araca yuklenmez ve disariya gonderilmez.

Sonraki filtre, Cop Kutusu ve UI donma olcumleri icin
  docs/LUM_Performans_Teshis_Plan_2026-11-11.md
belgesine bakin.

Guvenlik: Rapora/parola/TGT/kurum ici kimlikler yazilmamasi hedeflenmistir;
ancak paylasmadan once dosyalari mutlaka inceleyip gerektiginde maskeleyin.
EPYS API'ye istek atmaz. Ortak Parquet/manifestleri degistirmez.
