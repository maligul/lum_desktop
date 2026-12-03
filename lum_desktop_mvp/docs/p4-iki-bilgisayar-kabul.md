# P4 — İki Bilgisayarlı Kabul Testi Kılavuzu (EXE + canlı klasör) — v0.1.40

**Amaç:** Aynı ortak klasörü kullanan iki bilgisayarda kilitlerin ve Çöp
Kutusu işlemlerinin birbirini doğru engellediğini kanıtlamak. Bu geçerse B1
(durdur/devam) ve B2 (Çöp Kutusu) "üretimde kullanmayın" notları kalkar.

## Roller
- **PC1 (sizin bilgisayarınız):** Python kurulu. Kilitleri `p4_test_root.py`
  ile tutar, dosya özetlerini alır, isterse uygulamayı da açar.
- **PC2 (çalışma arkadaşınız):** Yalnızca **EXE**. Uygulamada normal işlemleri
  yapar ve engellenmesi gereken yerde engellendiğini görür.
- Testler **canlı ortak klasörde** yapılır. Test konusu olarak gerçek ama
  önemsiz çekimler kullanılır; kalıcı silme yalnız gerçekten gereksiz bir
  çekimde yapılır.

## Kurallar
- İki bilgisayarda **aynı sürüm** (v0.1.40). Ortak klasöre erişen eski
  sürümlü EXE'ler test boyunca kapalı olmalı.
- Testi, başka kimsenin veri çekimi yapmadığı bir saatte yapın: PC1'in
  tuttuğu yazıcı kilidi birkaç dakika boyunca o dönemin çekimini engeller.
- `.lock`, `.guard`, `journal.json`, `_tombstones` dosyalarını elle silmeyin
  (T8'deki boş klasör hariç).
- PC1 komutları proje klasöründe PowerShell'de çalışır. Her komut
  `.\.venv\Scripts\python.exe scripts\p4_test_root.py` ile başlar; aşağıda
  kısaca **`p4 …`** yazılmıştır.

## Hazırlık

**H1. EXE (PC1):**
```powershell
Rename-Item release release_eski -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe scripts\build_windows.py
```
`release\LUMDesktop` klasörünü (yanına mevcut `config.toml` ile) PC2'ye
kurun. İki bilgisayarda pencere başlığı **LÜM Desktop v0.1.40** olmalı.

**H2. PC1'de uygulama (T6–T8 için):**
`.\.venv\Scripts\python.exe -m lum_app.desktop.app --config config.toml`
(veya PC1'e de aynı EXE'yi kurun).

**H3. Test konusu "KONU" seçimi (PC1):**
Veri Yönetimi → LÜM Özet → eski bir dönem → **Tamamlanmış çekimleri
listele** → listeden **eski, başarısız** bir çekim seçin (birden fazla varsa en
küçüğü). Run ID, grup ve dönemini not edin. Bu çekim taşınıp geri
yüklenecek; sonunda yerinde kalacak.

**H4. Başlangıç durumu (PC1):** `p4 status` → çıktıyı saklayın.

## Bölüm A — EPYS gerekmez (≈45 dk)

### T1 — Aynı dönem için iki çekim olamaz
1. PC1: `p4 hold-writer-lock --live --period 2026-10 --seconds 300`
2. PC1 (ikinci PowerShell): `p4 status` → "Yazıcı kilitleri" altında
   `monthly_summary_2026-10.lock  PC1-adı  PID` görünmeli.
3. PC2: Veri Yönetimi → işlem **LÜM Özet**, dönem **Ekim 2026**, kullanıcı
   adı kendi adı, parola alanına **`test`** → **Veri Yenilemeyi Başlat**.
4. **Beklenen:** PC2 hemen "Bu dönem/veri türü için başka bir yenileme
   çalışıyor: PC1-adı / PID …" hatası verir. Kilit EPYS'ye bağlanmadan önce
   kontrol edilir; giriş denemesi yapılmaz (otomatik testle güvenceli).
   **2. adımda kilidi görmeden PC2'de Başlat'a basmayın:** kilit yoksa
   çekim başlar ve yanlış parola tek bir başarısız giriş denemesi olur.
5. PC1: Ctrl+C ile kilidi bırakın.

### T2 — Kapanan bilgisayarın kilidi devralınmaz
1. PC1: `p4 hold-writer-lock --live --period 2026-10 --seconds 600`
2. Kilit alındı yazınca bu PowerShell penceresini **X ile kapatın**
   (çökmeyi taklit eder; kilit dosyası kalır).
3. PC1 (yeni PowerShell): `p4 status` → kilit hâlâ PC1 adına görünür.
4. PC2: T1'deki **Başlat**'ı tekrarlayın. **Beklenen:** yine reddedilir;
   PC2 başka bilgisayarın kilidini asla devralmaz.
5. PC1: `p4 hold-writer-lock --live --period 2026-10 --seconds 30` →
   **Beklenen:** PC1 kendi ölü kilidini kurtarıp alır ("kilit alındı"),
   30 sn sonra bırakır. `p4 status` → kilit yok.

### T3 — Sorgulanan çekim taşınamaz
1. PC1: `p4 hold-lease --live --run-id KONU --seconds 300`
2. PC2: Veri Yönetimi → KONU'nun grubu/dönemi → **Tamamlanmış çekimleri
   listele** → KONU → **Silme Önizlemesi** → **Seçili Çekimi Çöp Kutusuna Taşı**.
3. **Beklenen:** "halen sorgulanıyor veya dışarı aktarılıyor" ile reddedilir.
4. PC1: Ctrl+C.

### T4 — Yazılmakta olan gruptaki çekim taşınamaz
1. PC1: `p4 hold-writer-lock --live --group <KONU grubu> --period <KONU dönemi> --seconds 300`
2. PC2: KONU'yu taşımayı deneyin.
3. **Beklenen:** "aynı dönem/grup için bir çekim halen çalışıyor" ile
   reddedilir. PC1: Ctrl+C.

### T6 — Taşıma ve diğer bilgisayarda görünürlük
1. PC1: `p4 snapshot --run-id KONU` → "N dosya kaydedildi".
2. PC1 uygulamasında KONU'nun dönemini 1. ekranda açık bırakın.
3. PC2: KONU'yu **taşıyın**; Onay'dan bitene kadar geçen **süreyi** not edin.
4. PC1: ~10 sn bekleyip başka ekrana geçip dönün (gerekirse iki kez).
   **Beklenen:** KONU seçilemez; Çöp Kutusu → Listeyi Yenile'de görünür.
5. PC1: `p4 verify-run --run-id KONU` → **Beklenen:**
   `COP_KUTUSUNDA … SONUC: BAYT BAYT AYNI`.

### T7 — Geri yükleme bayt bayt aynı
1. PC1 uygulaması: Çöp Kutusu → KONU → **Seçili Çekimi Geri Yükle**.
2. PC2: başka ekrana geçip dönün → KONU yeniden seçilebilir, sorgulanır.
3. PC1: `p4 verify-run --run-id KONU` → `AKTIF … BAYT BAYT AYNI`.

### T8 — Geri yükleme hiçbir şeyin üzerine yazmaz
1. PC2: KONU'yu yeniden taşıyın.
2. PC1 Dosya Gezgini: ortak klasörde
   `data\<grup>\period=<dönem>\run_id=<KONU>` klasörünü **boş** olarak
   oluşturun.
3. PC2: Çöp Kutusu → KONU → Geri Yükle. **Beklenen:** çakışma nedeniyle
   reddedilir.
4. PC1: oluşturduğunuz **boş** klasörü silin. PC2: Geri Yükle → başarılı.
5. PC1: `p4 verify-run --run-id KONU` → `AKTIF … BAYT BAYT AYNI`.

### T9 — Takılı çekimler, kilit varken kapatılmaz
Canlı klasördeki 3 gerçek takılı çekim kullanılır (2 × hourly_detail
2026-08, 1 × approved_meter 2026-07).
1. PC1: `p4 hold-writer-lock --live --group hourly_detail --period 2026-08 --seconds 300`
2. PC2: Çöp Kutusu → **Takılı Çekimleri Bul**. **Beklenen:** yalnız
   approved_meter 2026-07 listelenir (hourly olanlar kilit yüzünden yok).
   **Vazgeç**.
3. PC1: Ctrl+C. PC2: tekrar **Takılı Çekimleri Bul** → 3 çekim →
   **Seçilenleri Kapat** → "3 çekim kapatıldı".
4. PC1: `p4 status` → üçü `failed`.

### T11 — Kalıcı silme (geri alınamaz)
Konu: T9'da kapatılan **approved_meter 2026-07** çekimi (çökmüş, 1 dosyalık
yarım çekim). Başka bir çekim seçecekseniz gerçekten gereksiz olmalı.
1. PC1: `p4 snapshot --run-id <bu Run ID>`
2. PC2: Veri Yönetimi → approved_meter / Temmuz 2026 → listele → çekimi
   **taşıyın**; **süreyi** not edin.
3. PC2: Çöp Kutusu → çekim → **Seçili Çekimi Kalıcı Sil** → Run ID'ye
   bilerek **yanlış** bir değer yazın. **Beklenen:** silinmez.
4. Tekrar → doğru Run ID + son onay. **Beklenen:** silinir.
5. PC1: `p4 verify-run --run-id <Run ID>` → `BULUNAMADI` (beklenen).

### T10 — Sütun sözlüğünde kayıp güncelleme olmaz
1. İki bilgisayar: **Sütun Sözlüğü** ekranını açın, aynı sütunu seçin.
2. PC2: görünen adı `P4 test B` yapın, **kaydetmeyin**.
3. PC1: görünen adı `P4 test A` yapıp **kaydedin**.
4. PC2: şimdi kaydedin. **Beklenen:** revizyon değiştiği için reddedilir;
   PC2 yenileyince `P4 test A` görünür.
5. PC1: geçmişten bu değişikliği **Geri Al** (sözlük eski hâline döner).

T5 (başka çekimin kullandığı veri) canlı klasörde yapay bir manifest
gerektirdiği için yapılmaz; otomatik testlerle doğrulanır
(`test_trash_link_scan.py`, `test_trash_inventory.py`).

## Bölüm B — Gerçek EPYS (tek bilgisayar yeterli)

### T12 — Güvenli Durdur → aynı Run ID ile devam
1. Zaten yenilemek istediğiniz bir dönem için LÜM Özet çekimi başlatın.
2. Birkaç batch yazıldıktan sonra **Güvenli Durdur**; "Durduruldu" yazana
   kadar bekleyin (pencere bu sırada kapanmamalı).
3. **Devam edilebilir çekimleri listele** → aynı Run ID'yi seçin → Başlat.
4. **Beklenen:** aynı Run ID ile tamamlanır; 1. ekranda satır sayısı, aynı
   dönemin önceki tam çekimiyle tutarlı, tekrar eden kayıt yok.

### T13 — Çökme sonrası güvenlik
1. Bir çekim sürerken Görev Yöneticisi'nden uygulamayı **sonlandırın**.
2. PC2 varsa aynı dönem için Başlat → **Beklenen:** reddedilir.
3. PC1'de uygulamayı açın → Devam edilebilir çekimleri listele → yarım
   çekim (`running`) listede → seçip devam edin. **Beklenen:** PC1 kendi
   ölü kilidini kurtarır, aynı Run ID ile tamamlanır.

## Sonuç formu

```
H4  status alındı: E/H
T1  : GECTI / KALDI — PC2 mesajı:
T2  : GECTI / KALDI —
T3  : GECTI / KALDI —
T4  : GECTI / KALDI —
T6  : GECTI / KALDI — taşıma süresi: ___ sn; verify-run:
T7  : GECTI / KALDI — verify-run:
T8  : GECTI / KALDI — verify-run:
T9  : GECTI / KALDI —
T11 : GECTI / KALDI — taşıma süresi: ___ sn
T10 : GECTI / KALDI —
T12 : GECTI / KALDI / YAPILMADI
T13 : GECTI / KALDI / YAPILMADI
```
Bir adım beklenenden farklıysa: ekrandaki mesajın tam metni + o an
`p4 status` çıktısı. Takılırsanız durun; kilitler süre dolunca veya Ctrl+C
ile kendiliğinden bırakılır.
