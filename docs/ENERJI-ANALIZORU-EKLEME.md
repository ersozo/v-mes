# Enerji Analizörü Ekleme

Bu doküman, yeni bir enerji analizörünün V-MES'e sıfırdan nasıl ekleneceğini adım adım anlatır. Örneklerde Siemens SENTRON PAC3220 kullanılır.

```
Analizör ──Modbus──► PLC (DB) ──S7, TCP 102──► Edge (Node-RED) ──► V-MES
```

V-MES analizöre doğrudan bağlanmaz. Analizörü PLC okur ve değerleri bir DB'ye yazar; V-MES bu DB'yi yalnızca okur, PLC'ye hiçbir şey yazmaz.

**Adımlar:** [1. Bilgileri toplayın](#1-bilgileri-toplayın) → [2. PLC'yi hazırlayın](#2-plcyi-hazırlayın) → [3. Adresi ve birimi test edin](#3-adresi-ve-birimi-test-edin) → [4. Analizörü ekleyin](#4-analizörü-ekleyin) → [5. Dağıtın](#5-dağıtın) → [6. Değerleri doğrulayın](#6-değerleri-doğrulayın)

## 1. Bilgileri toplayın

| Bilgi | Nereden | Örnek |
|---|---|---|
| V-MES'te **mühendis** veya **yönetici** yetkisi | V-MES yöneticisi | |
| PLC'nin IP adresi, rack ve slot | TIA Portal → Device configuration | `192.168.10.21`, 0, 1 |
| PLC'yi okuyan edge | V-MES → Edge cihazları | |
| Verinin bulunduğu DB'nin numarası ve başlangıç ofseti | TIA Portal ([2. adım](#2-plcyi-hazırlayın)) | DB120, 2408 |
| Akım trafosu oranı | Trafonun etiketi | 250/5 |
| Analizörün ekranındaki toplam aktif güç ve aktif enerji | Analizörün başında, 3. ve 6. adımda | 2,46 kW, 316.868 kWh |

Akım trafosu oranı **analizörün kendi ayarına** girilir, V-MES'e girilmez. Analizörde yanlışsa V-MES'teki güç ve tüketim de yanlış olur.

## 2. PLC'yi hazırlayın

### Veri düzenini belirleyin

| PLC'deki durum | V-MES'te seçilecek veri düzeni | PLC'de yapılacak |
|---|---|---|
| Analizör zaten `EnS_typeEnergyAdv` tipinde bir yapıya okunuyor | **Siemens Energy Suite** | Yok; yapının ofsetini not edin |
| Böyle bir yapı yok | **V-MES (DB_Energy)** | [plc/EnergyMeter.scl](plc/EnergyMeter.scl) dosyasını ekleyin |

**Siemens Energy Suite:** DB'yi TIA Portal'da açın ve `voltage1N` alanının **Offset** sütunundaki değeri not edin. Başlangıç ofseti budur. Her PLC'de farklı olabilir, başka bir PLC'den kopyalamayın.

**V-MES (DB_Energy):** `EnergyMeter.scl` dosyasını TIA Portal'da **External source files** altına ekleyip blokları üretin. PLC programı, analizörden okuduğu değerleri dosyanın başındaki kurallara göre bu DB'ye yazmalıdır.

### PLC ayarlarını kontrol edin

- [ ] DB → Properties → Attributes → **Optimized block access** kapalı (kapalıyken Offset sütunu görünür).
- [ ] CPU → Protection & Security → **Permit access with PUT/GET communication** açık.
- [ ] Online izlemede gerilim 230 V, frekans 50 Hz civarında. Değerler 0 ise önce PLC ile analizör arasındaki haberleşmeyi düzeltin.

> **Dikkat:** Optimized block access ayarını değiştirip DB'yi PLC'ye yüklemek, DB'deki değerleri sıfırlayabilir. Üretim dururken yapın.

## 3. Adresi ve birimi test edin

Bu test, yanlış ofseti ve yanlış birimi kayıt başlamadan yakalar.

1. **PLC konfigüratörü**'nde bu PLC'ye bağlı makineyi açın.
2. Aşağıdaki adresleri geçici tag olarak ekleyin.
3. **Bağlantıyı test et** düğmesine basın ve değerleri okuyun.
4. Sayfadan **kaydetmeden** çıkın.

Tablodaki sayıyı başlangıç ofsetine ekleyin. Örnekler DB120 ve 2408 ofseti içindir.

| Değer | Siemens Energy Suite | Örnek adres | V-MES (DB_Energy) | Beklenen |
|---|---|---|---|---|
| Gerilim L1 | ofset + 0 | `DB120,REAL2408` | ofset + 8, REAL | 230 civarı |
| Frekans | ofset + 36 | `DB120,REAL2444` | ofset + 116, REAL | 50 civarı |
| Toplam aktif güç | ofset + 84 | `DB120,REAL2492` | ofset + 56, REAL | Analizör ekranıyla aynı güç |
| Aktif enerji | ofset + 112 | `DB120,LREAL2520` | ofset + 120, DWORD | Analizör ekranıyla aynı enerji |

### Birimi belirleyin

Okunan sayıyı analizörün ekranıyla karşılaştırın.

| Analizörün ekranı | Testte okunan | Birim |
|---|---|---|
| 2,46 kW | 2458 | **W** |
| 2,46 kW | 2,458 | **kW** |
| 316.868 kWh | 316868390 | **Wh** |
| 316.868 kWh | 316868,39 | **kWh** |

PAC3220'de bugüne kadar **W** ve **Wh** geldi. Yine de her yeni PLC'de kontrol edin.

V-MES (DB_Energy) düzeninde birim seçilmez: güç W, enerji 0,01 kWh olmalıdır. 316.868 kWh, DB'de 31686800 olarak görünür.

## 4. Analizörü ekleyin

**Enerji → Analizör ekle** deyin ve formu doldurun.

### Analizör bilgileri

| Alan | Ne girilir |
|---|---|
| **Ad** | Ekranlarda ve raporlarda görünecek ad. Ör. `Kiefel 10` |
| **Kod** | Küçük harf, rakam ve tire. Ör. `kiefel-10`. **Sonradan değiştirilemez** |
| **Model** | Analizörün modeli; bilgi amaçlıdır |
| **Makine** | Analizörün ölçtüğü makine. Seçince PLC adresi, port, rack, slot ve edge makineden gelir. Fabrika veya pano analizöründe boş bırakın |
| **Üst sayaç** | Bu tüketim başka bir analizörden de geçiyorsa o analizör. Seçilmezse aynı tüketim fabrika toplamında iki kez sayılır |
| **En yüksek güç (kW)** | Hattın çekebileceği en büyük güç ([hesabı aşağıda](#en-yüksek-güç)) |
| **Sözleşme gücü (kW)** | Yalnızca fabrikanın ana giriş analizöründe, elektrik sözleşmesindeki güç. Diğerlerinde boş bırakın |

### PLC bağlantısı

| Alan | Ne girilir |
|---|---|
| **PLC adresi** | Analizörü okuyan **PLC'nin** IP adresi (analizörün değil) |
| **Edge** | Bu PLC'ye erişebilen edge. Aynı PLC'den okunan makineyle aynı olmalı |
| **Veri düzeni** | 2. adımda belirlediğiniz düzen |
| **DB numarası** | Ör. `120` |
| **Başlangıç ofseti** | Energy Suite'te `voltage1N`'in, V-MES düzeninde `Meter[1]`'in ofseti |
| **Port / Rack / Slot** | S7-1200/1500 için genellikle 102 / 0 / 1 |
| **Okuma (sn)** | 5 yeterlidir |
| **Aktif** | İşaretli olmalı; pasif analizör okunmaz |

### Yalnızca Siemens Energy Suite düzeninde

| Alan | Ne girilir |
|---|---|
| **Enerji birimi** | 3. adımda bulduğunuz birim (genellikle **Wh**) |
| **Güç birimi** | 3. adımda bulduğunuz birim (genellikle **W**) |
| **Sağlıklı status** | Boş bırakın. Bazı PLC'lerde veri düzgünken de `16#FFFF` gelir |
| **Endeks adresi** | Boş bırakın. Yalnızca `totalActEnergy` makine kapanınca sıfırlanıyorsa kalıcı sayacın adresini yazın (ör. `DB120,LREAL2538`). Bu sayacın birimi de seçtiğiniz enerji birimiyle aynı olmalı |

> **Dikkat:** Yanlış birim, güç ve tüketimi **1000 kat** saptırır. Birim sonradan düzeltilse bile önceden kaydedilen tüketim ve maliyet raporlarda yanlış kalır.

### Yalnızca V-MES (DB_Energy) düzeninde

**Sıra:** Analizörün dizideki yeri. PLC tek analizör okuyorsa `1`.

### En yüksek güç

V-MES bu değeri, hatalı sayaç sıçramalarını tüketim saymamak için kullanır. Akım trafosunun **primer** akımından hesaplanır (400 V, üç faz):

**kW ≈ primer akım (A) × 0,7**

| Akım trafosu | Hesaplanan | Girilebilecek değer |
|---|---|---|
| 100/5 | 69 kW | 100 |
| 250/5 | 173 kW | 200 |
| 400/5 | 277 kW | 350 |
| 600/5 | 416 kW | 500 |

Hesaplanandan biraz yüksek girin; düşük değer gerçek tüketimin bir kısmının sayılmamasına yol açabilir. Trafo oranını bilmiyorsanız hazır gelen `5000` kalabilir.

Doldurunca **Kaydet** deyin.

## 5. Dağıtın

Kaydetmek analizörü yalnızca tanımlar. **Okuma, dağıtımdan sonra başlar.**

1. Kaydettikten sonra 30 saniye bekleyin; V-MES yeni analizörü bu sürede tanır.
2. **PLC konfigüratörü → Node-RED dağıtımı** kartında değişiklikleri kontrol edin. Listede **enerji analizörleri** görünmelidir.
3. **Dağıt** deyin ve sonucun başarılı olduğunu görün.

Analizörün PLC adresini, DB'sini, ofsetini veya birimini her değiştirdiğinizde yeniden dağıtın.

## 6. Değerleri doğrulayın

Bir dakika bekleyip **Enerji** sayfasında analizörü açın ve analizörün ekranıyla karşılaştırın:

- [ ] Durum **Çalışıyor**.
- [ ] Gerilim 230 V, frekans 50 Hz civarında.
- [ ] Güç (kW) analizörün ekranıyla aynı.
- [ ] Endeks (kWh) analizörün ekranıyla aynı.
- [ ] Makine çalışınca güç artıyor.

Güç veya endeks 1000 kat farklıysa birimi hemen düzeltip yeniden dağıtın.

## Sorun giderme

| Ekranda görünen | Olası neden | Yapılacak |
|---|---|---|
| **Veri gelmedi** | Akış dağıtılmamış | 5. adımı uygulayın |
| **PLC'ye ulaşılamıyor** | IP, rack/slot veya edge yanlış; TCP 102 kapalı; DB numarası ya da ofset hatalı | 3. adımdaki testi yapın, hata mesajı nedeni gösterir |
| **Analizör okunamıyor** | PLC analizörle haberleşemiyor | Analizörün beslemesini ve Modbus bağlantısını kontrol edin |
| **Ölçüm yenilenmiyor** | PLC, DB'deki değerleri güncellemiyor | PLC'de okuma bloğunu, V-MES düzeninde `UpdateCount`'un arttığını kontrol edin |
| **Enerji yok / makine kapalı** | Gerilim ve frekans 0 | Makine kapalıysa normaldir; çalışıyorsa analizörü kontrol edin |
| Güç ve tüketim 1000 kat fazla veya az | Birim yanlış | Birimi düzeltin, kaydedip dağıtın |
| Anlamsız gerilim veya frekans | Veri düzeni ya da ofset yanlış | 2. ve 3. adımı tekrarlayın |
| Fabrika toplamı beklenenden yüksek | Alt analizörde üst sayaç seçilmemiş | **Üst sayaç** alanını doldurun |

Bağlantı testinin verdiği hatalar:

| Hata | Çözüm |
|---|---|
| DB bulunamadı | DB numarasını ve DB'nin PLC'ye yüklendiğini kontrol edin |
| Geçersiz adres | Ofseti kontrol edin, Optimized block access'i kapatın |
| PLC okumaya izin vermedi | PUT/GET iznini açın |

## Analizörü kaldırma veya değiştirme

- **Ayar yanlışsa** silmeyin; **Düzenle** ile düzeltip yeniden dağıtın.
- **Ölçüm geçmişi olan analizör silinemez.** Kullanımdan kalkanı **Düzenle → Aktif** işaretini kaldırarak pasifleştirin ve dağıtın.
- **Aynı PLC adresi, DB, ofset ve sıra ikinci kez tanımlanamaz**; pasif analizör de bu adresi tutar.
