# LÜM Desktop v0.1.54: 21 dağıtım bölgesi, K10 düzeltmesi

## 1. Kurulum

ZIP'i proje klasörünün üzerine açın; yeni paket gerekmiyor.

**Hızlı kontrol:**

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_risk.py --config config.toml --run --mirror
```

Tanı yaklaşık 20 dakika sürer. Sunumdan önce zorunlu değildir.

## 2. 21 dağıtım bölgesi (ED)

**Bölge nasıl belirlenir** (kurum üzerinden):
1. Okuyan kurum adı "(ED)" içeriyorsa bölge o ED'dir.
2. Diğer kurumlarda (OSB, BÖLGE MÜDÜRLÜĞÜ ve diğerleri):
   - kurumun ID'si alınır,
   - onaylı sayaçta (Ekran 2) bu ID'li satırların en sık görülen şehri bulunur,
   - Ekran 2'de o şehirde en sık görülen (ED) kurumun bölgesi olur.

   Örnek: KARDEŞLER OSB (ID 54) → Ekran 2'de ID 54 → MUĞLA → MUĞLA'daki (ED) → ADM ED.

   Arazi santralleri (tesisat no) kendi Ekran 2 kayıtları olmasa da kurumları üzerinden eşlenir.
3. Kurumun Ekran 2'de hiç satırı yoksa sırayla:
   - sayacın kendi şehri,
   - kurum adındaki şehir ("DENİZLİ OSB" → DENİZLİ),
   - hiçbiri yoksa kurum kendi adıyla kalır. Tanı bunları "eşlenemeyen" diye listeler.

Şehir adları Türkçe harf farkına dayanıklı karşılaştırılır (İ/I).

**Nerede kullanılır:**
- Risk listesinde ve Excel'de yeni sütun "Dağıtım Bölgesi (ED)".
- K2 akran grupları bölge bazında: "bölge AKDENİZ … · Güneş · çatı · BURDUR".
- K10 referansları ve özeti bölge bazında.

## 3. K10: kW başına (kapasite faktörü) karşılaştırma ve referans seçimi

**Hesap (değişmedi):** Karşılaştırma veriş miktarına göre değil, her saat **kW başına üretime** (kapasite faktörü) göre yapılır.

- Santralin kapasite faktörü: o saatteki üretim kWh ÷ kurulu kW.
- Referans: aynı bölgede, aynı gün ve saatteki referans santrallerin kapasite faktörlerinin ortancası.
- "kW başına üretim %…": santralin kapasite faktörünün referansa oranı. Ay boyunca güçle ağırlıklandırılır.
- Örnek: arazi 1000 kW → 500 kWh (0,50); yakındaki 100 kW → 45 kWh (0,45). Oran 0,90, yani %10 sapma; %30 eşiğinin altında, bulgu yok.

**Referans seçimi** (Ayarlar → K10 → "Çatı santrallerinin referansı"):
- **Arazi profili (çatı ↔ arazi)**, varsayılan: çatı santralleri bölgenin arazi santrallerinin kW başına üretimiyle karşılaştırılır.
- **Çatı profili (çatı ↔ çatı)**: çatı santralleri bölgedeki diğer çatı santralleriyle karşılaştırılır.
- Arazi santralleri her durumda arazi santralleriyle karşılaştırılır.
- Bölgede referans sınıfından 5'ten az santral varsa o sınıfın Türkiye geneli kullanılır; o da 5'ten azsa karşılaştırma yapılmaz.

**Bölge özeti:** "Araziye göre seviye" sütunu, her bölgede çatı santrallerinin kW başına üretiminin arazinin kaçta kaçı olduğunu gösterir. Örneğin 0,37, çatının araziye göre kW başına %63 daha az ürettiği anlamına gelir.

**23.12 tanısındaki 0,37 hakkında:** Yüklemeler ham üretim olduğuna göre bu fark net verişten gelmiyor. Çatı santralleri, beyan edilen kurulu güçlerine göre arazinin yaklaşık üçte biri kadar üretiyor görünüyor. Tanının "sınıf çatı / arazi" satırları ortanca kurulu gücü, aylık kapasite faktörünü, en yüksek saatin güce oranını ve kapasite faktörü 0,03'ün altında kalan santral sayısını verir. Bu satırlar farkın genel bir düşüklükten mi, yoksa beyan edilen gücü fiilen ulaşılan gücün çok üstünde olan bir grup santralden mi geldiğini gösterir. İkinci durumda o santraller tam K10'un bulması gereken vakalardır.
