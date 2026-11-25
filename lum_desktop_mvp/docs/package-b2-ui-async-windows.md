# v0.1.31 - Paket B2: Hizli Silme Onizlemesi ve Bolumlu Veri Yonetimi

## Neler degisti?

- Veri Yonetimi: **1 Yeni Veri Cekimi ve Devam Etme**, **2 Silme Islemleri ve Cop Kutusu**,
  **3 Islem Gunlugu** basliklari tek tikla acilip kapanir. Ilk bolum acik,
  diger ikisi kapali baslar. Icerik uzun olursa ekran kaydirilabilir.
- Silme donemi ve veri grubu, veri cekme doneminden/isleminden bagimsiz secilir.
  Secilen silme grubu/donemi degisince onceki aday liste ve onizleme gecersiz sayilir.
- Silinecek cekimler, dosya sahipligi/onizleme ve tasima **arka plan is parcaciginda**
  calisir. Dosya sayisi, incelenen manifest sayisi ve gecen sure goruntulenir.
  Tasima boyunca tekrar islem baslatmak engellenir; uygulamayi zorla kapatmayin.
- Onizleme tamamlansa bile tasima servisinin icinde, ag kilitleri altinda **tam
  guvenlik kontrolu yeniden yapilir**. Onizlemedeki eski bilgi ile silmeye
  kesinlikle yetki verilmez.
- Cop Kutusu ekranindaki liste de arka planda yenilenir. Tasima sonrasinda
  kullanilmayan diger veri ekranlari toplu ve senkron olarak yenilenmez.
  Tekrar acildiklarinda guncellenirler.

## Ortam guvenligi

Bu kaynak kodu ve testler, GERCEK ortak LUM_DB'yi degistirmeden gelistirildi.
**Canli LUM_DB'de Cop Kutusuna Tasi veya Kalici Sil denemeyin.**
Test icin `config.toml` icinde `common_root_dir` yolunu, bagimsiz bir
`LUM_B2_TEST` kopyasina ayarlayin. Klasorun tam yedegini alin.

Eski 0.1.28/0.1.29 veya Cop Kutusu protokolunu bilmeyen istemciler ayni
paylasima eszamanli yazmamali; iki bilgisayarli SMB kilit testleri
yapilmadan ortak uretim kokune gecilmemeli.

## Windows test komutu

PowerShell proje kokunde, mevcut `.venv` ile:

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest tests\test_trash_inventory.py tests\test_trash_inventory_progress.py tests\test_trash_move_progress.py tests\test_management_trash_async_qt.py tests\test_trash_page_async_qt.py tests\test_main_window_lazy_trash_refresh_qt.py tests\test_trash_screen_qt.py tests\test_trash_transactions.py tests\test_trash_restore_purge.py tests\test_run_use.py tests\test_trash_guard_thread.py tests\test_version_metadata.py -q -rs
Remove-Item Env:QT_QPA_PLATFORM
```

Bu testler gecici `tmp_path` veri klasorlerinde calisir. Beklenmedik FAIL
veya ERROR olursa testin tamamini paylasin. `-rs` atlanan testlerin
nedenini gosterir. Ayrica proje testlerini `python -m pytest -q` ile calistirin.

## Elle kabul - izole bir test kokunde

1. Uygulamayi normal Qt ekran modunda baslatin (`QT_QPA_PLATFORM=offscreen`
   ortamini kapatin). Veri Yonetimi'nde **Silme Islemleri** bolumunu acin;
   Yeni Veri Cekimi ve Islem Gunlugu bolumlerini acip kapatin.
2. Test donemi ve grubu secin; **Tamamlanmis Cekimleri Listele**'ye tiklayin.
   Listeleme surerken tarih takvimini veya menuyu acmayi deneyin: pencere
   yanit vermeye devam etmeli.
3. Kucuk bir test run'i secin, **Silme Onizlemesi**'ne tiklayin.
   Dosya/manifest taramasi ve gecen sure gorunmeli; sistem kilitlenmemeli.
4. **Cop Kutusuna Tasi**'yi secin. Onay kutusu ciktiginda yanlis Run ID'yi
   secmediginizi kontrol edin. Test dosyalari tasindiktan sonra Cop Kutusu
   ekraninda gozukmeli ve normal cekim listesinden cikmalidir.
5. **Geri Yukle** ile eski Run ID'yi ve dosyalari geri alin. Test kopyasindaki
   kaynak/geri-yuklenen SHA-256 degerlerinin ayni oldugunu dogrulayin.
6. Bir baska test run'i bagimli veya kullanimda iken tasima denemesi
   basarisiz olmali. Guvenlik kontrolu devre disi kalmamali.
7. Ikinci bilgisayardan ayni paylasima okuma/Excel sorgusu baslatip tasima
   engelini test edin. Kalici silme gerekiyorsa yalniz yedeklenmis kopya
   test run'inda iki asamali onayi deneyin.

## Donma yeniden gorulurse

- Islem durumunda son hangi asama gorunuyordu (`dosyalar`, `manifestler`,
  `ag kilidi`, `tasiniyor`)? Kac saniye gecmisti?
- Ekran butonlari tiklanabiliyor muydu, yoksa yalniz tarama mi uzuyordu?
- Ayni test paylasimindaki diger bilgisayarlarda aktif cekim var miydi?
- Pencereyi zorla kapatmayin; agdaki aktif tasima tamamlanabilmeli. Gerekirse
  test kokunun jurnalini saklayip `Yarim Kalan Islemleri Kontrol Et`'i kullanin.

Bu surumde agdaki toplam tarama suresi sifira inmez; **Qt ekrani taramayi
beklemez**. Ag gecikmesini dusurmek icin tek gecisli `os.scandir` kullanilir;
fakat shared-reference kontrolu guvenlik nedeniyle tum ilgili manifestleri
incelemek zorundadir. Gercek Windows/SMB hizina dair sure garantisi yoktur.
