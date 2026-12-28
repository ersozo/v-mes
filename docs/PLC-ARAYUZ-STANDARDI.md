# Standart PLC Arayüzü (MES_Arayuz, DB5000) — v1

Yeni makinelerde ve hatlarda V-MES'in okuyacağı bütün sinyaller tek bir DB'de, her PLC'de **aynı numara ve aynı düzende** toplanır. Böylece:

- Her makinede tag listesi aynıdır. V-MES'te **Başka makineden kopyala** ile tanımlanır; yalnızca edge ve PLC adresi değişir.
- Makine programının iç DB'leri değişse bile V-MES adresleri kaymaz.
- Sinyallerin anlamı makineden makineye değişmez. Raporlar bütün makinelerde aynı şeyi ölçer.

Mevcut makineler (ör. Mekanik) olduğu gibi kalır. Standart, yeni makinelere ve programına zaten girilen makinelere uygulanır.

| | |
|---|---|
| DB | `DB5000 "MES_Arayuz"`, optimize edilmemiş, kalıcı (Retain), 400 bayt |
| İstasyon tipi | `"MES_Istasyon"` (UDT, 12 bayt), en fazla 30 istasyon |
| Kaynak dosyalar | [`infra/plc/MES_Istasyon.udt`](../infra/plc/MES_Istasyon.udt), [`infra/plc/MES_Arayuz.db`](../infra/plc/MES_Arayuz.db) |
| Yön | PLC programı **yazar**, V-MES yalnızca **okur** |

---

## 1. TIA Portal'a alma

1. Proje ağacında PLC → **External source files** → **Add new external file** → önce `MES_Istasyon.udt`, sonra `MES_Arayuz.db`.
2. `MES_Istasyon.udt` → sağ tık → **Generate blocks from source**. UDT *PLC data types* altında oluşur.
3. `MES_Arayuz.db` için aynı işlem. DB *Program blocks* altında oluşur.
4. DB → **Properties**:
   - *General* → *Number*: **5000** (*Automatic* kapalı).
   - *Attributes* → **Optimized block access kapalı** (kaynakta zaten kapalıdır; kontrol edin).
   - DB editöründe **Retain** işaretli olmalı. Sayaçlar güç kesintisinde sıfırlanmamalıdır.
5. DB editöründe **Offset** sütununu kontrol edin: `UretimSayaci` 4.0, `IstasyonSayisi` 38.0, `Istasyon[1]` 40.0, `Istasyon[2]` 52.0 olmalı.
6. CPU özelliklerinde **PUT/GET erişimi** açık olmalı ([YENI-MAKINE-EKLEME.md](YENI-MAKINE-EKLEME.md) §1).
7. Programda DB'yi dolduran bir FC/FB yazın ve her çevrimde çağırın (bkz. §3). `ArayuzVersiyon := 1` da her çevrimde yazılsın. Başlangıç değeri, DB yeniden başlatılırsa (reinitialize) kaybolabilir.

> DB5000 o PLC'de doluysa başka numara kullanılabilir, ama V-MES'te bütün adresler o numaraya göre girilmelidir ve *Başka makineden kopyala* sonrası DB numarası elle değiştirilmelidir. Mümkünse 5000'i boşaltın.

---

## 2. Düzen ve V-MES adresleri

### Makine bölümü

| Ofset | Ad | Tip | V-MES adresi | V-MES rolü |
|---|---|---|---|---|
| 0.0 | `Calisiyor` | Bool | `DB5000,X0.0` | `running` (Çalışıyor) |
| 0.1 | `Arizada` | Bool | `DB5000,X0.1` | proses |
| 2 | `ArayuzVersiyon` | Int | `DB5000,INT2` | proses |
| 4 | `UretimSayaci` | UDInt | `DB5000,DWORD4` | `total_count` (Toplam sayaç) |
| 8 | `HurdaSayaci` | UDInt | `DB5000,DWORD8` | `scrap_count` (Hurda sayacı) |
| 12 | `ArizaKodu` | Int | `DB5000,INT12` | `fault_code` (Arıza kodu) |
| 14 | `ModelNo` | Int | `DB5000,INT14` | proses |
| 16–37 | `Yedek[1..11]` | Int | — | — |
| 38 | `IstasyonSayisi` | Int | `DB5000,INT38` | proses |
| 40 | `Istasyon[1..30]` | MES_Istasyon | aşağıda | |

### İstasyon bölümü

n. istasyonun başlangıcı **B = 40 + (n − 1) × 12**.

| Ofset | Ad | Tip | V-MES adresi |
|---|---|---|---|
| B + 0.0 | `Calisiyor` | Bool | `DB5000,X<B>.0` |
| B + 0.1 | `ParcaVar` | Bool | `DB5000,X<B>.1` |
| B + 0.2 | `CikisBekliyor` | Bool | `DB5000,X<B>.2` |
| B + 0.3 | `Arizada` | Bool | `DB5000,X<B>.3` |
| B + 2 | `Sayac` | UDInt | `DB5000,DWORD<B+2>` |
| B + 6 | `ArizaKodu` | Int | `DB5000,INT<B+6>` |
| B + 8 | `Yedek[1..2]` | Int | — |

| İst. | B | Calisiyor | ParcaVar | CikisBekliyor | Arizada | Sayac | ArizaKodu |
|---|---|---|---|---|---|---|---|
| 1 | 40 | X40.0 | X40.1 | X40.2 | X40.3 | DWORD42 | INT46 |
| 2 | 52 | X52.0 | X52.1 | X52.2 | X52.3 | DWORD54 | INT58 |
| 3 | 64 | X64.0 | X64.1 | X64.2 | X64.3 | DWORD66 | INT70 |
| 4 | 76 | X76.0 | X76.1 | X76.2 | X76.3 | DWORD78 | INT82 |
| 5 | 88 | X88.0 | X88.1 | X88.2 | X88.3 | DWORD90 | INT94 |
| 6 | 100 | X100.0 | X100.1 | X100.2 | X100.3 | DWORD102 | INT106 |
| 7 | 112 | X112.0 | X112.1 | X112.2 | X112.3 | DWORD114 | INT118 |
| 8 | 124 | X124.0 | X124.1 | X124.2 | X124.3 | DWORD126 | INT130 |
| 9 | 136 | X136.0 | X136.1 | X136.2 | X136.3 | DWORD138 | INT142 |
| 10 | 148 | X148.0 | X148.1 | X148.2 | X148.3 | DWORD150 | INT154 |

İstasyonsuz (tek istasyonlu) makinede `IstasyonSayisi = 0` olur ve dizi boş kalır.

---

## 3. Sinyal kuralları (PLC programcısı için)

### Genel

- **Durumlar seviye olmalı, darbe olmamalı.** V-MES DB'yi genelde saniyede bir okur. Bir okuma aralığından kısa süren 1'ler kaçabilir. Adet bilgisi bu yüzden bitlerden değil, sayaçlardan alınır.
- **Sayaçlar hiç sıfırlanmaz:** vardiya, model değişimi, operatör resetinde de. Yalnızca artar. UDInt sınırında (4.294.967.295) kendiliğinden 0'a dönmesi sorun değildir. DB kalıcı (Retain) olduğu için güç kesintisinde değer korunur.
- **Arıza kodları reset edilene kadar kalır.** Arıza giderilip operatör resetleyince 0 olur. Aynı anda birden fazla arıza varsa **ilk oluşan** yazılır; o resetlenmeden başkası üzerine yazılmaz.
- Kullanılmayan alanlar ve istasyonlar **0** kalır.

### Makine alanları

| Alan | 1 / değer ne zaman | Not |
|---|---|---|
| `Calisiyor` | Makine **otomatik çevrimde ve aktif olarak üretiyor** | Manuel mod, ayar, arıza, acil stop, malzeme bekleme, çıkış dolu ve operatör bekleme durumlarında **0**. Normal çevrim içindeki kısa boşluklarda (parça arası) **1 kalmalı**. Öneri: `Otomatik AND NOT Arizada AND (çevrim aktif OR son çevrim bitişinden beri < 2 × ideal çevrim süresi)`. V-MES'in kullanılabilirlik ve duruş hesabı bu bitten yapılır. |
| `Arizada` | Makinede reset bekleyen arıza var | |
| `ArayuzVersiyon` | Sabit **1** | Düzen değişirse artırılır. |
| `UretimSayaci` | Makineden çıkan her parçada +1, **iyi ve hurda dahil** | V-MES: iyi = toplam − hurda. Seri istasyonlu makinede son istasyonun çıkışı. |
| `HurdaSayaci` | Her NOK parçada +1 | NOK parça `UretimSayaci`'na da sayılmış olmalı. Makine NOK ayırt edemiyorsa 0 kalır, hurdayı operatör girer. |
| `ArizaKodu` | Aktif ilk arıza kodu, yoksa 0 | Kodların listesi (kod → metin) V-MES'e ayrıca verilir. Arızalar yalnızca HMI alarm bitleriyle tanımlıysa 0 bırakılabilir; V-MES alarm word'lerini HMI'nın kendi tag'lerinden okur, bu DB'ye kopyalanmaz. |
| `ModelNo` | Çalışan modelin numarası, bilinmiyorsa 0 | Makine bazında benzersiz numaralar. Model listesi V-MES'e verilir (ileride ürünün otomatik seçimi için). |
| `IstasyonSayisi` | Kullanılan istasyon sayısı | Sabit. |

### İstasyon alanları

| Alan | 1 / değer ne zaman |
|---|---|
| `Calisiyor` | İstasyon **işlem yapıyor** (otomatik çevrimde, parça üzerinde çalışıyor) |
| `ParcaVar` | İstasyonda işlenecek veya işlenmiş parça/palet var |
| `CikisBekliyor` | İstasyon işini bitirdi, parça çıkışta, ama sonraki istasyon/konveyör dolu olduğu için **ilerleyemiyor** |
| `Arizada` | İstasyonun kendi arızası aktif (reset bekliyor) |
| `Sayac` | İstasyondan çıkan her parçada +1 (iyi + hurda), hiç sıfırlanmaz |
| `ArizaKodu` | İstasyonun aktif ilk arıza kodu, yoksa 0. İsteğe bağlı |

V-MES bir istasyonun durumunu şu öncelikle yorumlar. Programcının bu dört biti birbiriyle tutarlı yazması yeterlidir:

| Öncelik | Koşul | İstasyon durumu | Anlamı |
|---|---|---|---|
| 1 | `Calisiyor = 1` | **Çalışıyor** | |
| 2 | `Arizada = 1` | **Arıza** | Sorun istasyonun kendisinde |
| 3 | `CikisBekliyor = 1` | **Bloke** | Sorun sonraki istasyonlarda |
| 4 | `ParcaVar = 0` | **Aç** | Sorun önceki istasyonlarda |
| 5 | diğer | **Bekliyor** | Parça var, yol açık, ama çalışmıyor: operatör, manuel mod, ayar |

`Calisiyor` ile `CikisBekliyor` aynı anda 1 olmamalıdır.

---

## 4. Montaj bandı (taslak)

Bant da aynı DB ile tanımlanır. **Bant tek makine**, bant istasyonları `Istasyon[n]` olur:

| Alan | Bantta anlamı |
|---|---|
| `UretimSayaci` | Banttan çıkan ürün (son istasyon çıkışı) |
| `Istasyon[n].ParcaVar` | İstasyonda ürün/palet var |
| `Istasyon[n].CikisBekliyor` | İstasyondaki iş bitti (ör. gönder butonuna basıldı), ama ürün sonraki istasyona geçemiyor |
| `Istasyon[n].Sayac` | İstasyondan çıkan ürün |

Kesinleşmesi gerekenler: bandın `Calisiyor` tanımı, gönder butonunun tam olarak ne yaptığı, istasyon başına tek palet mi yoksa tampon mu olduğu, manuel istasyonlarda `Calisiyor`'un anlamı. Bunlar netleşince bu bölüm güncellenecek.

---

## 5. V-MES'te tanımlama

[YENI-MAKINE-EKLEME.md](YENI-MAKINE-EKLEME.md) akışı aynen geçerlidir. Bu DB'ye özel olanlar:

- **6. adım (makine formu):** *Çalışma durumu kaynağı* → **PLC durum tag'i**. *Hurda kaynağı* → `HurdaSayaci` kullanılıyorsa **PLC hurda sayacı**, değilse **operatör girişi**.
- **7. adım (içe aktarma):** DB5000'i PDF olarak yazdırın (`Istasyon` dizisini açık bırakın) ve içe aktarın. Seçilecek satırlar:

  | Satır | Tag adı önerisi | Rol | İstasyon |
  |---|---|---|---|
  | `Calisiyor` | `calisiyor` | Çalışıyor | — |
  | `UretimSayaci` | `uretim_sayaci` | Toplam sayaç | — |
  | `HurdaSayaci` | `hurda_sayaci` | Hurda sayacı (kullanılıyorsa) | — |
  | `ArizaKodu` | `ariza_kodu` | Arıza kodu | — |
  | `ArayuzVersiyon` | `arayuz_versiyon` | Proses | — |
  | `ModelNo` | `model_no` | Proses | — |
  | `Istasyon[n].Calisiyor` (1..IstasyonSayisi) | `ist<n>_calisiyor` | Proses | n (otomatik gelir) |

  `ParcaVar`, `CikisBekliyor`, istasyon sayaçları ve istasyon arıza kodları şimdilik okunmaz. V-MES'te aç/bloke analizi hazır olunca (önce bir pilot makinede) eklenecek. PLC tarafında yine de doldurulmalıdırlar ki o gün PLC'ye tekrar girmek gerekmesin.
- **Bağlantıyı test et:** `arayuz_versiyon` **1** göstermeli. 0 görünüyorsa DB numarası yanlış veya program DB'yi yazmıyordur.
- Aynı arayüzlü ikinci makinede: **Başka makineden kopyala**. Yalnızca edge, PLC adresi ve kullanılan istasyon sayısına göre istasyon tag'leri değişir.

---

## 6. Teslim kontrol listesi (PLC programcısı → MES mühendisi)

- [ ] DB5000 `MES_Arayuz` kaynaktan oluşturuldu, optimize edilmemiş, Retain; ofsetler §2 ile aynı.
- [ ] PUT/GET açık.
- [ ] `ArayuzVersiyon` = 1, `IstasyonSayisi` doğru.
- [ ] `Calisiyor` manuel modda, arızada ve malzeme beklemede 0; normal üretimde parça aralarında 1 kalıyor.
- [ ] `UretimSayaci` her çıkan parçada (hurda dahil) +1; resetlenmiyor; PLC kapatılıp açılınca değer korunuyor.
- [ ] `HurdaSayaci` kullanılıyor mu? (evet / hayır)
- [ ] Arıza kodu listesi (kod → metin) veya HMI alarm dışa aktarımı verildi.
- [ ] Model numarası listesi verildi (kullanılıyorsa).
- [ ] Her istasyon için `Calisiyor`, `ParcaVar`, `CikisBekliyor`, `Arizada`, `Sayac` dolduruluyor ve §3'teki öncelik tablosuna göre tutarlı.

---

## Sürüm geçmişi

| Sürüm | Tarih | Değişiklik |
|---|---|---|
| 1 | 2026-12-15 | İlk sürüm |
