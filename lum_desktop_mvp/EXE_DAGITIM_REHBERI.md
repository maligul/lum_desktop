# LÜM Desktop — EXE Oluşturma ve Dağıtım Rehberi

Bu işlem yalnızca EXE'yi hazırlayacak geliştirme bilgisayarında yapılır. Son
kullanıcıların bilgisayarına Python kurulmaz.

## 1. Ön koşullar

- Windows 10/11 64-bit
- Python 3.14 64-bit
- Proje klasörü yerel diskte olmalı (ör. `C:\LUM_BUILD\lum_desktop_mvp`)
- EXE oluştururken şirket ağına/API'lere bağlanmak gerekmez

PowerShell'i proje klasöründe açın ve sürümü kontrol edin:

```powershell
py -3.14 --version
```

## 2. Temiz sanal ortam ve bağımlılıklar

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## 3. Canlı servise bağlanmadan test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Bütün testler başarılı olmadan EXE oluşturmayın. Testler sahte istemcilerle
çalışır; canlı servis URL'lerine istek göndermez.

## 4. EXE paketini oluşturma

Eski `release` klasörü varsa önce yeniden adlandırın; script eski çıktıyı
korumak için üzerine yazmaz.

```powershell
Rename-Item release release_eski -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe scripts\build_windows.py
```

İşlem sonunda iki çıktı oluşur:

```text
release\LUMDesktop\LUMDesktop.exe
release\LUMDesktop-vX.Y.Z-windows-x64.zip
```

Uygulama `onedir` olarak paketlenir. `LUMDesktop.exe` dosyasını klasörden tek
başına ayırmayın; yanındaki DLL ve paketler gereklidir.

## 5. Dağıtım config dosyasını hazırlama

`release\LUMDesktop\config.example.toml` dosyasını `config.toml` adıyla
kopyalayın. Şu alanları kurum değerleriyle doldurun:

- `[paths].common_root_dir`
- `[auth].cas_url`
- `[services]` altındaki servis adresleri
- Gerekliyse SSL/CA ayarları

Kullanıcı adı ve parolayı `config.toml` içine yazmayın. Kullanıcı bunları
uygulamadaki Veri Yönetimi ekranına girer.

Saatlik çekim için önerilen başlangıç ayarları:

```toml
[http]
pool_connections = 20
pool_maxsize = 20

[etl]
max_workers = 15
approved_meter_max_workers = 15
approved_meter_pending_factor = 10
hourly_max_workers = 15
hourly_pending_factor = 10
hourly_write_queue_size = 2
approved_meter_hourly_write_queue_size = 1
approved_meter_hourly_pending_factor = 3
hourly_checkpoint_every = 250
```

`WinError 10048`, `10054`, çok sayıda timeout veya servisten `429` görülürse
ilgili `approved_meter_max_workers` veya `hourly_max_workers` değerini önce
10'a, gerekirse 8'e indirin.

## 6. EXE'yi hazırlayan bilgisayarda kabul testi

1. `release\LUMDesktop\LUMDesktop.exe` dosyasını açın.
2. Sol menüde bütün ekranların açıldığını kontrol edin.
3. Ortak kök yolunun sol tarafta doğru göründüğünü doğrulayın.
4. Önce küçük/tek dönemlik bir çekim yapın.
5. Hata Kayıtları ekranını, filtrelemeyi ve Excel aktarımını deneyin.
6. Uygulamayı kapatıp açarak verilerin ortak alandan yeniden göründüğünü kontrol edin.

## 7. Ekibe dağıtma

`config.toml` son haline getirildikten sonra `release\LUMDesktop` klasörünü
yeniden ZIP'leyin veya oluşturulan ZIP içine onaylı `config.toml` dosyasını
ekleyin. Ekibe ZIP dosyasını verin.

Kullanıcı adımları:

1. ZIP'i yerel bir klasöre çıkartır (ör. `C:\LUMDesktop`).
2. `LUMDesktop.exe` için masaüstü kısayolu oluşturur.
3. EXE'yi doğrudan ağ klasörü içinden değil yerel klasörden çalıştırır.
4. Veriler ortak UNC dizininden okunur; program dosyaları yerelde kalır.

## 8. Yeni sürüm dağıtma

Yeni sürümde kullanıcıların eski program klasörünün üzerine dosya kopyalaması
yerine yeni klasöre çıkartması daha güvenlidir:

```text
C:\LUMDesktop\v0.1.5\
C:\LUMDesktop\v0.1.6\
```

Eski `config.toml` yeni sürüm klasörüne kopyalanır. Ortak alandaki Parquet
verileri silinmez ve yeniden taşınmaz.

## 9. Antivirüs/kurum güvenliği

PyInstaller çıktısı kurum antivirüsü tarafından karantinaya alınırsa dosyayı
tekilleştirmeye veya korumayı kapatmaya çalışmayın. ZIP'in hash değerini ve
uygulama klasörünü kurum BT/güvenlik ekibine inceleme için iletin. Üretim
dağıtımında mümkünse kurum kod imzası kullanın.
