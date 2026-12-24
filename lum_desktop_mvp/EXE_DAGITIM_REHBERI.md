# LÜM Desktop — EXE oluşturma ve dağıtım

## 1. EXE'yi oluşturmak (geliştirici bilgisayarında, bir kez)

Proje klasöründe (`lum_desktop_mvp`), uygulamayı çalıştırdığınız sanal ortamla:

```powershell
.\.venv\Scripts\python.exe -m pip install "pyinstaller>=6.22,<7"
.\.venv\Scripts\python.exe scripts\build_windows.py
```

- Süre: 5–15 dakika. Uyarı satırları (`WARNING: ...`) normaldir.
- Betik en sonda oluşan EXE'yi `--self-check` ile bir kez çalıştırır. DuckDB, Parquet, K6 modeli (scikit-learn), Excel, Qt ve tüm uygulama modülleri denenir. Ekranda her biri için `TAMAM` görmelisiniz. Biri `HATA` derse paket oluşturulmaz; çıktıyı geliştiriciye iletin.
- Çıktılar:
  - `release\LUMDesktop\` — çalışan klasör (`LUMDesktop.exe` + `_internal\`)
  - `release\LUMDesktop-v<sürüm>-windows-x64.zip` — gönderilecek paket
- `release\LUMDesktop` zaten varsa betik durur, eskiyi silmez. Klasörü yeniden adlandırın ya da silin, sonra tekrar çalıştırın.

## 2. Kişiye göndermek

1. ZIP'i gönderin. ~300–500 MB olabilir; e-posta sınırını aşarsa ortak klasöre koyun.
2. Kişi ZIP'i **kendi bilgisayarında** bir klasöre açar, ör. `C:\LUMDesktop`. Ağ klasöründen çalıştırmak yavaştır.
3. Kendi `config.toml`'unuzu EXE'nin yanına koyun.
   - İçinde şifre yoktur. Şifre `EPYS_USERNAME`/`EPYS_PASSWORD` ortam değişkenlerinden ya da uygulamadaki giriş alanından okunur.
   - Yine de `[auth]`/`[http]` alanlarına kişisel bir bilgi yazdıysanız göndermeden önce silin.
   - Sertifika dosyası (`extra_ca_certs`) kullanıyorsanız onu da EXE'nin yanına koyun.
4. `LUMDesktop.exe`'yi çift tıklayarak açar.

## 3. Kişinin bilmesi gerekenler

- **Ortak klasöre erişim gerekir** (`common_root_dir`). Raporlar ve risk analizi oradaki verileri okur. Kişinin bu klasör için sizinle aynı yetkisi olmalı.
- **Veri çekmek (EPYS) için kendi EPYS kullanıcısı gerekir.** Yalnız mevcut verilere bakacak ve risk analizi çalıştıracaksa gerekmez.
- **İlk risk analizi uzun sürer.** Seçilen aylar önce yerel önbelleğe kopyalanır, değişkenler hesaplanır. Aynı aylar ikinci kez çok daha hızlı gelir.
- **Windows SmartScreen** "Windows bilgisayarınızı korudu" diyebilir: EXE imzasız. "Ek bilgi → Yine de çalıştır" ile açılır. Kurum politikası engelliyorsa BT'den izin gerekir.
- **Açılmazsa:** aynı klasörde komut satırından `LUMDesktop.exe --self-check` çalıştırın. Yanında `self_check.txt` oluşur; onu gönderin.

## 4. Yeni sürüm

Kaynak kod her değiştiğinde 1. adımı tekrarlayın. Kişi eski klasörü yenisiyle değiştirir ve `config.toml`'unu yeni klasöre taşır. Yerel önbellek (`%LOCALAPPDATA%` altında) korunur.
