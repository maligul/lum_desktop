# LÜM Desktop v0.1.49 — Risk Analizi Faz 1

## 1. Kurulum (PowerShell, proje klasöründe)

```powershell
cd C:\Users\ali.gul\Desktop\lumgui\lum_desktop_mvp
# ZIP'i bu klasörün üzerine açın
$env:PYTHONUTF8 = "1"; $env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rfs -p no:cacheprovider 2>&1 | Tee-Object lum_health_reports\pytest_v0149.txt
Remove-Item Env:QT_QPA_PLATFORM
```

Config değişikliği zorunlu değil: `[risk]` bölümü yazılmazsa varsayılanlar kullanılır. Değiştirmek isterseniz `config.example.toml` dosyasının sonundaki `[risk]` ve `[risk.weights]` bölümlerini kendi `config.toml` dosyanıza kopyalayın.

## 2. Önce tanı (veri hazır mı?)

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_risk.py --config config.toml --run
```

Ortak klasöre yazmaz. Bakılacaklar:
- **Kaynak türü değerleri:** "Güneş" satırında ✓ olmalı. Yoksa `[risk] solar_source_types` değerini verideki yazıma göre ayarlayın (yoksa gece güneş kontrolü çalışmaz).
- **Güç sütunları:** boş/0 sayıları. Gücü olmayan sayaçta kapasite faktörü ve kW başına değer hesaplanmaz.
- **Bölge kapsaması:** üretim sayaçlarının kaçında Ekran 2'den bölge bulunuyor (o dönem onaylı sayaç çekilmiş olmalı).
- `--run` bölümü: değişken tablosunun süresi, 500 saatten az verisi olan sayaç sayısı, her kontrolün bulgu sayısı ve süresi.

Çıktıyı paylaşın; eşikleri gerçek dağılıma göre birlikte ayarlarız.

## 3. Ekran: 8 Risk Analizi

1. **Dönem** aralığını (başlangıç – bitiş) ve **Tür**'ü (İkisi / Üretim / Tüketim) seçin.
2. Soldaki **Kontroller** tablosunda ağırlıkları gerekirse değiştirin (0 = skora girmez). **Ayarlar…** eşikleri yalnız bu çalıştırma için değiştirir.
3. **Çalıştır**. Her dönem için Ekran 4 saatlik verisinden değişkenler hesaplanır (dönem başına birkaç dakika sürebilir); ilerleme çubuğu dönemi gösterir.
   - **İptal**: hemen durur, sonuç yazılmaz.
   - **Güvenli durdur**: çalışan dönem bitince durur; biten dönemlerle "kısmi" sonuç üretilir.
4. **Tesis risk listesi**: risk skoruna göre sıralı (ilk 2000 tesis; arama kutusu hepsinde arar, tamamı Excel'de). Bir satır seçince altta o tesisin bütün bulguları (dönem, kontrol, neden) ve aylık üretim/tüketim grafiği.
5. **VKN-Grup özeti**, **Kurum bulguları** (K7), **Bulgular** (bütün bulgular) sekmeleri.
6. **Excel'e aktar…**: Genel Özet, Tesis Risk Listesi, Saatlik Anomaliler, VKN-Grup Analizi, Kurum Bulguları.
7. **Önceki sonuçlar ▾**: daha önceki çalıştırmaları yeniden açar (yerel önbellekte durur).

## 4. Kontroller ve skor

| Kontrol | Ne zaman tetiklenir (varsayılan) |
|---|---|
| K1 Gece güneş üretimi | Güneş santrali 22:00–05:00 arasında ≥ 3 saat veriş gösterir ya da gece üretimi aylık üretimin ≥ %1'i |
| K2 Akran sapması | Kapasite faktörü (tüketimde kW başına tüketim) akran grubundan çok farklı: dayanıklı z ≥ 3,5. Akran grubu kurum × kaynak × bölge; 10'dan az tesis varsa kurum × kaynak, sonra kaynak |
| K3 Dönemsel sıçrama | Aylık toplam önceki aya veya geçen yılın aynı ayına göre ≥ +%300 ya da ≤ −%75 (taban 1.000 kWh; önceki ay 0 ise değerlendirilmez) |
| K4 Grup içi sapma | Aynı VKN + Grup'ta (≥ 3 sayaç) kW başına değer grubun medyanından çok farklı: z ≥ 3 |
| K7 Kurum sayı sıçraması | Okuyan kurumun sayaç veya VKN-grup sayısı önceki aya göre ≥ 50 adet ya da (≥ 20 sayaçlı kurumda) ≥ %20 değişti — kurum bulgusu, tesis skoruna girmez |
| K8 Sıfır saat oranı | Sıfır saat oranı ≥ %50 ve akran grubunun %95'lik değerinin üstünde (güneşte gece saatleri sayılmaz) |

- Her kontrol eşikte 0,5, eşiğin çok üstünde 1,0 skor verir. **Risk** = uygulanabilen kontrollerin ağırlıklı ortalaması × 100 (K1 yalnız güneş üretiminde uygulanır). Tek bir kontrol tam skorla en fazla kendi ağırlık payı kadar risk verir (ör. K1 tek başına 30); birden çok kontrol tetiklenen tesisler öne çıkar. Bir kontrolün daha etkili olmasını isterseniz ağırlığını artırın.
- 500 saatten az verisi olan sayaç akran, grup içi ve sıfır saat kontrollerine girmez (az veriyle sahte sapma olmasın).

## 5. Sırada (v0.1.50)

Isolation Forest (makine öğrenmesi anomali skoru), usulsüzlük karşılaştırması (usulsüz VKN-gruplardaki sayaçların öncesi/sırası değişimi ve benzer davranan kayıtsız tesisler), Excel'in Usulsüzlük Karşılaştırması ve Model İstatistikleri sayfaları, risk sonucunun Analiz ekranında tablo olarak kullanılması.
