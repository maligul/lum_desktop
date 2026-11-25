# Entegrasyonu Tamamlamak İçin Gereken Bilgiler

Gerçek değerleri maskeleyebilirsiniz. Her servis için tek bir request ve 1–3
örnek `body.content.items` kaydı yeterlidir.

## Gerekli örnekler

1. `get_all_tax_no` yanıtındaki bir item ve toplam sayfa alanları.
2. Üretim özet (`request_1`) item kolonları/örnek JSON.
3. Tüketim özet (`request_2`) item kolonları/örnek JSON.
4. Usulsüzlük özet (`request_3`) item kolonları/örnek JSON.
5. Onaylı sayaç yanıtından tek full satır, varsa partial satır ve iç içe objeler.
6. Saatlik üretim request payload + örnek yanıt.
7. Saatlik tüketim request payload + örnek yanıt.
8. Saatlik usulsüzlük kullanılacaksa request payload + örnek yanıt.

## Teyit gereken iki karar

- İlk tarifte ekran 4 için iki servis (üretim/tüketim), sonraki açıklamada üç
  servis (usulsüzlük dâhil) geçiyor. Config varsayılanında saatlik usulsüzlük
  kapalıdır; teyit edilirse açılır.
- Usulsüzlük özet satırının onaylı sayaçla birleştirilmesini sağlayan EIC/meterId
  alanı henüz bilinmiyor. Üretim ve tüketimde `meterId` otomatik üretiliyor;
  usulsüzlük için kolon adı ayrıca verilmelidir.

Kullanıcı adı/parola paylaşılmamalıdır. Yalnız CAS ve servis URL'leri
`config.toml` içine kurum ortamında eklenir.

