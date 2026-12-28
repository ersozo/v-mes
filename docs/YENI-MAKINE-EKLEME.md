# Yeni Makine Ekleme — İş Akışı

Bu doküman, sisteme yeni bir makinenin (ve PLC'sini okuyan edge'in) nasıl ekleneceğini adım adım anlatır. Sistemin kurulumu için [KURULUM-UBUNTU.md](KURULUM-UBUNTU.md), genel bilgi için [README](../README.md).

Bir makinenin PLC'si iki yoldan biriyle okunur (ARCHITECTURE.md §14.1). İki yol aynı kurulumda, hatta aynı hatta birlikte kullanılabilir:

```
HUBBOX:    PLC (S7) ──102──► HUBBOX (Node-RED) ──MQTT 8883 (TLS)──► Sunucu (V-MES)
                                  ▲
                                  └──── HTTPS 1880 (akış dağıtımı) ─── V-MES

Doğrudan:  PLC (S7) ◄──102── Sunucu (V-MES içindeki Node-RED → iç ağda MQTT)
```

V-MES okuma akışlarını her edge'e **ayrı ayrı** dağıtır ve edge'deki diğer (MES dışı) akışlara dokunmaz.

## 0. HUBBOX mı, doğrudan mı?

| Soru | Doğrudan (sunucu edge'i) | HUBBOX |
|---|---|---|
| PLC'nin fabrika ağında **benzersiz** bir IP'si var mı? | Evet | Hayır: üreticinin varsayılanı (ör. `192.168.10.1`), izole makine ağı |
| IT, sunucudan bu IP'ye **TCP 102** iznini verdi mi? | Evet | Gerekmez |
| Tipik makine | Yeni makineler ve hatlar | Eski makineler |

Doğrudan erişimde 2. adım (HUBBOX hazırlığı) atlanır; 3. adımda yalnızca TCP 102 kuralı istenir; 5. adımda HUBBOX eklenmez, kurulumdaki tek **Sunucu (doğrudan)** edge'i kullanılır. Bu edge yoksa bir kez eklenir (KURULUM-UBUNTU.md §6.4).

---

## Özet

| # | Adım | Kim | Nerede | Süre |
|---|---|---|---|---|
| 1 | PLC hazırlığı | Otomasyon | TIA Portal | değişir |
| 2 | HUBBOX hazırlığı (yalnızca HUBBOX) | Otomasyon / saha | HUBBOX | ~30 dk |
| 3 | Ağ erişimi | IT | Güvenlik duvarı | — |
| 4 | Sinyalleri belirleme | Mühendis + üretim | — | ~15 dk |
| 5 | Edge'i ekleme ve kontrol | Mühendis | **Edge cihazları** | 2 dk |
| 6 | Makineyi tanımlama | Mühendis | **PLC konfigüratörü** | 5 dk |
| 7 | Tag'leri içe aktarma | Mühendis | **PLC konfigüratörü** | 5 dk |
| 8 | Dağıtım | Mühendis | **PLC konfigüratörü** | 1 dk |
| 9 | Doğrulama | Mühendis | **Canlı panel**, **Edge cihazları** | 5 dk |
| 10 | Ürün ve çevrim süreleri | Mühendis | **Tanımlar** | 5 dk |
| 11 | Kullanıma alma | Üretim | **Operatör ekranı** | — |

Altyapı kurulduktan ve HUBBOX hazırsa 5–10. adımlar toplam 15–20 dakika sürer.

---

## 1. PLC hazırlığı (TIA Portal)

> **Yeni makine veya programına girilen makine:** V-MES sinyalleri standart arayüz DB'sinde toplanır: `DB5000 "MES_Arayuz"`, kaynak dosyaları hazır. Kurallar, adresler ve programcı kontrol listesi: [PLC-ARAYUZ-STANDARDI.md](PLC-ARAYUZ-STANDARDI.md). Bu durumda 4. adımdaki sorular standartla zaten yanıtlanmıştır. Aşağıdaki maddeler mevcut DB'lerin doğrudan okunduğu eski makineler için de geçerlidir.

- [ ] **PUT/GET erişimi açık:** CPU özellikleri → *Protection & Security* → *Connection mechanisms* → **"Permit access with PUT/GET communication from remote partner"**.
- [ ] **Okunacak DB optimize edilmemiş:** DB özellikleri → *Attributes* → **"Optimized block access" kapalı**. DB editöründe **"Offset" sütunu görünüyorsa** DB optimize edilmemiştir.
- [ ] **Sayaçlar uygun tipte:** üretim/hurda sayaçları **DInt, UDInt, DWord, Word, UInt veya LReal** olmalı. Int (işaretli 16 bit) taşınca negatife düşer ve sıfırlanmadan ayırt edilemez. 16 bit sayaçların 65.535 → 0 taşması sistemde kayıpsız hesaplanır. LReal sayaç en yakın tam sayıya yuvarlanarak okunur. Real (32 bit) sayaç kabul edilmez: ~16,7 milyondan sonra +1 artışları kaybolur.

> **Mevcut DB optimize edilmişse:** mevcut bloklara dokunmadan standart arayüz DB'si (`DB5000 "MES_Arayuz"`, [PLC-ARAYUZ-STANDARDI.md](PLC-ARAYUZ-STANDARDI.md)) eklenip ilgili değerler PLC programında buraya kopyalanır. PLC'ye yükleme gerektirir; otomasyon ekibiyle planlayın.

**Dışa aktarma:** İçe aktarma için DB'nin ad / veri tipi / ofset bilgisi gerekir. En kolayı: DB'yi açın → **Print** → yazıcı olarak *Microsoft Print to PDF* → PDF kaydedin. Struct ve dizileri tablo içinde **açık (genişletilmiş)** bırakın; kapalı satırların alanları PDF'e basılmaz. Alternatif: DB editöründe satırları seçip kopyalayın (7. adımda yapıştırılabilir) veya tabloyu Excel/CSV olarak hazırlayın.

## 2. HUBBOX hazırlığı

- [ ] HUBBOX kurumsal ağa bağlı ve sabit IP'li (ör. `10.146.168.19`).
- [ ] HUBBOX içinde Docker üzerinde **Node-RED** çalışıyor (3.x / 4.x / 5.x).
- [ ] Node-RED'de **`node-red-contrib-s7` (3.x)** yüklü (☰ → *Manage palette* → *Installed*).
- [ ] Node-RED editörü/Admin API'si **kullanıcı adı ve şifreyle korunuyor**. Bilgiler tüm HUBBOX'larda aynı ve sunucunun `.env` dosyasındaki `EDGE_NODERED_USER` / `EDGE_NODERED_PASSWORD` ile eşleşiyor. Varsayılan şifreler değiştirilmeli.
- [ ] HUBBOX saati **NTP ile senkron** (zaman damgaları HUBBOX'ta atanır). Panelde NTP ayarı olmadığından Portainer'a `ntp-sync` stack'i kurulur (`infra/hubbox/ntp-sync.yml`, adımlar: KURULUM-UBUNTU.md §6.1). Sistem kaymayı ölçer; 30 saniyeyi aşarsa uyarı verir.
- [ ] HUBBOX'ın makine ağı tarafında PLC'ye erişim var (mevcut Node-RED akışlarıyla doğrulanabilir).
- [ ] Güvenlik: HUBBOX güvenlik duvarında PLC'nin 102 portu yalnızca HUBBOX'ın kendisine açık.

## 3. Ağ erişimi (IT)

| Yön | Port | Amaç |
|---|---|---|
| Sunucu → HUBBOX | TCP 1880 (HTTPS) | HUBBOX: akış dağıtımı ve kontrol (Node-RED Admin API) |
| HUBBOX → Sunucu | TCP 1883 (TLS: 8883) | HUBBOX: telemetri (MQTT) |
| Sunucu → PLC | TCP 102 (S7, ISO-on-TCP) | Doğrudan erişim: PLC okuma. Bağlantıyı yalnızca sunucu başlatır; PLC → sunucu kuralı gerekmez. Firewall uygulama denetimi S7 trafiğini engellememeli |

## 4. Sinyalleri belirleme

Makine için hangi PLC sinyallerinin ne anlama geldiğini üretimle birlikte netleştirin:

| Soru | Sistemdeki karşılığı |
|---|---|
| Makineden çıkan **biten ürün** adedi hangi sayaçta? | `total_count` rolü (zorunlu) |
| Ayrı bir **hurda / NOK** sayacı var mı? | Varsa `scrap_count` rolü; yoksa hurdayı operatör girer (*Hurda kaynağı: operatör*) |
| Makinenin **çalıştığını** hangi sinyal gösteriyor? | `running` (bit) veya `state_code` (1 = çalışıyor); yoksa *sayaç hareketinden* (eşik süresiyle) |
| İzlenmek istenen **proses değerleri** (sıcaklık, basınç, sensörler…) | `process` rolü |
| Makine durunca PLC **arıza kodu** veya **HMI alarmı** veriyor mu? | Tek sayısal kod: `fault_code` rolü; WinCC alarm bitleri: `alarm_bits` rolü + kod listesi (7. adım, *Arıza kodları*) |
| Bir parçanın **ideal çevrim süresi** (ürün/model başına) | **Tanımlar → Ürünler** (10. adım) |

> **Seri istasyonlu makineler** (parça istasyonlardan sırayla geçiyor): makine **tek makine** olarak tanımlanır; üretim adedi **son istasyonun** sayacından alınır. İstasyonları ayrı makine yapmak aynı parçayı her istasyonda yeniden sayar ve hat/fabrika toplamlarını şişirir. İstasyonların **koşu bitlerine istasyon numarası** verilirse makine detayında **İstasyonlar** (darboğaz) analizi açılır (7. adım).

## 5. Edge'i ekleme ve kontrol

**Doğrudan erişim:** Kurulumdaki **Sunucu (doğrudan)** edge'i kullanılır; yeni edge eklenmez. Yalnızca **Kontrol** ile Node-RED'in hazır olduğunu doğrulayın.

**HUBBOX:** **Edge cihazları → Edge ekle**, tür **HUBBOX**

| Alan | Örnek | Not |
|---|---|---|
| Kod | `hubbox-mekanik` | küçük harf, rakam, tire; **sonradan değiştirilemez** (MQTT topic'inde ve Node-RED sekme kimliklerinde kullanılır) |
| Ad | Mekanik HUBBOX | |
| Node-RED adresi | `https://10.146.168.19:1880` | sunucudan erişilebilen adres |

Ardından **Kontrol**: tüm maddeler ✓ olmalı (erişim, kimlik doğrulama, Node-RED ve `node-red-contrib-s7` sürümü, MQTT adresi). Kontrol hiçbir şeyi değiştirmez; HUBBOX'taki mevcut sekmeleri ve S7 bağlantılarını listeler.

## 6. Makineyi tanımlama

**PLC konfigüratörü** → fabrika → (gerekirse alan ekleyin; kısa ad = bölüm + fabrika numarası, ör. `mekanik-2`; UNS topic'i `{fabrika}/{alan}/{makine}/…`) → alanın yanındaki **+**:

- **Seri hat** (ör. montaj bandı): *Tekil makine* işaretsiz bir hat ekleyin, sonra hattın yanındaki **+** ile istasyonları/makineleri ekleyin.
- **Tek başına makine** (ör. Mekanik): *Tekil makine* işaretli bir hat ekleyin. Hat adı genellikle makinenin adıdır. Kaydedince doğrudan makine formu açılır; ekranlarda hat seviyesi görünmez. Tekil makinede en fazla bir makine olabilir.

Vardiya planı hat bazındadır: seri hattaki bütün makineler hattın planını, tekil makine kendi planını kullanır.

Makine formu:

| Alan | Açıklama |
|---|---|
| Makine kodu | ör. `mekanik-01`; **sonradan değiştirilemez** |
| Ad | ekranlarda görünen ad |
| Çalışma durumu kaynağı | *PLC durum tag'i* (bit/durum kodu varsa) veya *sayaç hareketinden* |
| Hareketsizlik eşiği | sayaç modunda: sayaç bu süre artmazsa "duruyor". **İdeal çevrim süresinin en az 2–3 katı** olmalı (ör. 19 sn çevrimde 60 sn) |
| Hurda kaynağı | *PLC hurda sayacı* veya *operatör girişi* |
| Edge | 5. adımdaki HUBBOX veya **Sunucu (doğrudan)** |
| PLC adresi | HUBBOX: HUBBOX'ın makine ağındaki adres (ör. `192.168.10.1`); her HUBBOX'ın kendi izole ağı olduğundan aynı adres tekrar edebilir. Doğrudan: PLC'nin fabrika ağındaki benzersiz IP'si |
| Port / rack / slot | 102 / 0 / 1 (S7-1200/1500); S7-300: slot 2 |
| Okuma periyodu | 1000 ms genelde yeterli; hızlı sayaçlarda 500 ms |

## 7. Tag'leri içe aktarma

**Tag'ler → TIA'dan içe aktar**

1. **Dosya** seçin (TIA'dan yazdırılmış **PDF**, Excel veya CSV) ya da **DB editöründen yapıştır** ile kopyaladığınız satırları yapıştırın. DB numarası dosyada yoksa elle girin (PDF'te başlıktaki `[DB200]`'den okunur).
2. **Satırları oku**: Excel/CSV/yapıştırmada sütunlar içeriğe göre tanınır (ad, veri tipi, `892.1` biçiminde ofset). PDF'te sütunlar tablo başlığından (*Name / Data type / Offset*; TIA dili İngilizce veya Almanca), struct hiyerarşisi addaki girintiden okunur. Struct/dizi elemanları ad öneki olur (`MakinaIstasyonData[2].kosuBiti` → `DB200,X902.2`). Bir PDF'te birden fazla DB varsa yalnızca ilki okunur.
3. Okunmayan satırlar nedeniyle gösterilir (String, LInt/LWord gibi 64 bit tamsayılar, Time/DTL…). **LReal** okunur: adresi `DB300,LREAL16` biçimindedir (bkz. *LReal tag'leri*). Tipi boş bırakılmış bit satırları Bool varsayılır ve **"doğrulayın"** notuyla işaretlenir.
4. Almak istediğiniz satırları seçin; gerekirse **tag adını** kısaltın (ör. `ist7_sayac`), **rol** ve **birim** atayın. *Sayaç adayı*, *çalışıyor adayı* etiketleri yalnızca öneridir.
   - Toplam sayaç, hurda sayacı, çalışıyor bit'i ve durum kodu rolleri **yalnızca bir** tag'e atanabilir.
   - **İstasyon** sütunu: dizi elemanındaki koşu bitleri (`MakinaIstasyonData[n].kosuBiti`) otomatik olarak *n* numarasıyla gelir. Bkz. aşağıdaki *İstasyon (darboğaz) analizi*.
5. **Aktar** → tag tablosuna eklenir; doğrulama anında çalışır (adres sözdizimi, rol–tip uyumu, zorunlu roller, aynı belleği okuyan tag uyarıları).
6. **Bağlantıyı test et** (kaydetmeden de çalışır): seçilen edge'in Node-RED'i PLC'yi formdaki ayarlarla bir kez okur ve her tag'in değerini gösterir. Değerleri TIA'daki canlı değerlerle karşılaştırın (ör. sayaç, çalışıyor bit'i). Edge'e birkaç saniyeliğine geçici bir test sekmesi dağıtılır; diğer makinelerin okuması kesilmez. PLC'ye ulaşılamıyorsa test ~30 sn sürer. Hata çıkarsa teşhis satırı nedeni söyler:
   | Teşhis | Ne yapılmalı |
   |---|---|
   | Bağlanılamadı (zaman aşımı) | IP, ağ erişimi; doğrudan erişimde sunucu → PLC TCP 102 kuralı (IT); HUBBOX'ta makine ağı |
   | Bağlantı reddedildi | IP'de S7 servisi yok veya port farklı |
   | Okumaya izin vermedi | CPU'da "Permit access with PUT/GET" ve erişim koruması |
   | Geçersiz adres / DB bulunamadı | Adres DB boyutunda mı, DB numarası doğru mu, DB'de "Optimized block access" kapalı mı (ilk hatalı tag adıyla gösterilir) |
7. **Kaydet**.

### LReal tag'leri

LReal (64 bit kayan nokta) Node-RED'in S7 sürücüsünde doğrudan yoktur. V-MES bunu kendisi çözer, HUBBOX'ta ek kurulum gerekmez:

- Adres `DB300,LREAL16` (kısa yazım `DB300,LR16`). Kullanılabildiği roller: *Toplam sayaç*, *Hurda sayacı*, *Proses değeri*. LReal dizisi (`LREAL16.4`) desteklenmez.
- Node-RED aynı 8 baytı bayt dizisi olarak okur (`DB300,BYTE16.8`) ve akıştaki fonksiyon sayıya çevirir. Sayaç rollerinde değer en yakın tam sayıya yuvarlanır (LReal 2⁵³'e kadar tam sayıları kayıpsız tutar).
- **Bağlantıyı test et** de aynı çevirmeyi yapar; gösterilen değer MES'in kaydedeceği değerdir.
- LReal sayacın taşma sınırı yoktur; değer geriye düşerse diğer sayaçlardaki kural geçerlidir (sıfıra yakınsa sıfırlama, değilse anomali).

### İstasyon (darboğaz) analizi

Seri istasyonlu makinelerde her istasyonun **koşu bitine** (Bool) tag tablosunda **İstasyon** numarası verilir. İstasyon bilgisi rolden bağımsızdır: son istasyonun koşu biti hem makinenin *Çalışıyor bit'i* olup hem de istasyon numarası taşıyabilir. Diğer istasyonların bitleri *Proses değeri* rolünde kalır. İstasyon bilgisi OEE'yi etkilemez.

**Makine detayı → İstasyonlar** kartı seçilen dönem (vardiya, bugün, son 24 saat, son 7 gün) için gösterir:

- **Çalışma oranı:** her istasyonun koşu bitinin 1 olduğu sürenin oranı. Seri hatta en yavaş istasyon en uzun çalışır, diğerleri onu bekler; **en yüksek oranlı istasyon darboğaz adayıdır**.
- **Zaman şeridi:** istasyon başına zaman kovalarında çalışma oranı (koyu = çok çalışıyor). Darboğazın vardiya içinde yer değiştirip değiştirmediği buradan görülür.
- **Tablo:** oran, yaklaşık çalışma süresi ve örnek sayısı.

> Koşu biti istasyonun *ne kadar* çalıştığını gösterir, *neden beklediğini* göstermez. Giriş/çıkış sensörleri de okunursa "parça bekliyor" (aç) ve "bloke" ayrımı yapılabilir; bu ileride değerlendirilecek (bkz. Mekanik örneği).

**Aynı tip makine** (aynı PLC programı): **Başka makineden kopyala** ile tag listesi ve bağlantı ayarları kopyalanır; yalnızca edge ve PLC adresi değiştirilir.

### Arıza kodları ve alarmlar (otomatik duruş nedeni)

Makine durduğunda PLC'nin verdiği **ilk** arıza kodu / alarm, makinenin kod listesindeki eşlemeyle duruş nedeni olarak atanır (kaynak: PLC). Operatör nedeni değiştirebilir; ham kod kayıtta kalır. Duruştan 5 sn önce ile 30 sn sonra arasında başlayan ilk kod alınır; duruş sırasında gelen sonraki alarmlar nedeni değiştirmez.

**Sinyal:**
- **Tek sayısal kod** (0 = arıza yok): tag'e *Arıza kodu* rolü (BYTE/INT/WORD/DINT). Kod, arıza resetlenene kadar PLC'de kalmalıdır.
- **WinCC alarm bitleri** (HMI *Discrete alarms*): her alarm bir bittir; PLC'de değişiklik gerekmez. Alarm dizilerini (*Trigger tag*'leri) *Alarm bitleri* rolüyle ekleyin: `DB10,WORD0.32` = 32 word'lük dizi, `DB10,WORD64` = tek word. **Tag adını HMI'daki tetik tag'inin adıyla aynı verin** (ör. `General` → `general`, `Alarms_ST01` → `alarms_st01`); içe aktarma alarmları bu adla eşleştirir. TIA içe aktarmada `Array[..] of Word` satırları "alarm dizisi adayı" olarak önerilir. Alarm word'leri telemetri olarak saklanmaz.

**Kod listesi** (makine seçiliyken konfigüratörde *Arıza kodları ve alarmlar* kartı):
1. WinCC'de **HMI alarms → Discrete alarms** → dışa aktar (.xlsx). **Dosyadan içe aktar** ile yükleyin: ID → kod, *Alarm text* → metin (varsa `tr-TR` sütunu), *Class* → grup, *Trigger tag + Trigger bit* → bit adresi. Metni boş yer tutucu satırlar (`ST05[025]:`) atlanır. Tetik tag'i makinede yoksa metinler alınır ama bit adresi boş kalır; tag'i ekleyip dosyayı yeniden yükleyin.
2. **Listeye uygula** → nedenleri seçin, uyarıları (*Duruşa sayılır* kutusu boş: ör. "gres seviyesi düşük") işaretleyin → **Kaydet**.
3. Toplu düzenleme için **Excel'e aktar** → *Duruş nedeni* ve *Duruşa sayılır* sütunlarını doldurun → aynı dosyayı yeniden yükleyin. Mevcut kodun nedeni yalnızca dosyada neden doluysa değişir; dosyada olmayan kodlar silinmez.
4. Eşlemeden önce açılmış duruşlar için **Geçmiş duruşlara uygula** (son 1/7/30/90 gün; yalnızca nedeni boş duruşlar).

Kartın üstünde duruşlarda görülüp listede olmayan kodlar, satırlarda son 30 gündeki duruş sayısı ve nedeni boş kalanlar görünür. Aynı HMI programını kullanan makinelerde **Başka makineden kopyala**.

**Kullanımda:** Operatör ekranında **PLC'nin atadığı nedenler** kartı son 8 saatin otomatik atanmış duruşlarını gösterir; yanlışsa dokunup düzeltilir. Nedeni boş duruşlarda "PLC kodu N — metin" ipucu görünür. **Makine detayı → Eşlenmemiş PLC kodları** en çok süre kaybettiren eşlenmemiş kodları listeler; buradan kod listesine geçilip eşlenir, ardından gerekirse **Geçmiş duruşlara uygula**.

## 8. Dağıtım

**Node-RED dağıtımı** kartı her edge için durumu gösterir (+ yeni sekme, ~ değişen, − kaldırılacak). İlgili HUBBOX'ın satırında **Dağıt** (veya **Tümünü dağıt**). Yalnızca değişen sekmeler yeniden başlatılır; diğer makinelerin okuması kesilmez. Erişilemeyen bir HUBBOX diğerlerinin dağıtımını engellemez. Geçmiş: **Geçmiş** düğmesi.

## 9. Doğrulama

- [ ] **Edge cihazları:** HUBBOX **Çevrimiçi**, saat **senkron**.
- [ ] **Canlı panel:** makine kartı birkaç saniye içinde *Çalışıyor* / *Duruyor* durumuna geçiyor.
- [ ] **Makine detayı:** tag değerleri her okumada güncelleniyor; sayaç makine çalışırken artıyor.
- [ ] Makineyi kısa süre durdurun (veya durmasını bekleyin): durum *Duruyor*'a geçiyor; 60 sn'yi aşan duruş, **Operatör ekranı**nda "nedeni girilmemiş duruş" olarak görünüyor.
- [ ] PLC'deki sayaç değeri ile ekrandaki değer aynı.

**Sorun olursa**

| Belirti | Bakılacak yer |
|---|---|
| Makine "Bağlantı yok", HUBBOX çevrimiçi | PLC erişimi: IP/rack/slot, PUT/GET; HUBBOX Node-RED'de MES sekmesindeki S7 düğümünün durumu |
| Makine "Bağlantı yok", sunucu edge'i çevrimiçi (doğrudan) | Sunucu → PLC TCP 102 kuralı (`mes exec nodered nc -zv <PLC IP> 102` veya Node-RED editöründe S7 düğümünün durumu); PUT/GET; IP çakışması |
| HUBBOX "Erişilemiyor" | HUBBOX → sunucu 1883 erişimi; `FLOW_MQTT_HOST` |
| Değerler anlamsız | Optimize DB (ofsetler kayar) veya yanlış veri tipi; TIA'daki ofsetlerle karşılaştırın |
| "Edge saati kaymış" uyarısı | HUBBOX NTP ayarı |

## 10. Ürün ve çevrim süreleri

**Tanımlar → Ürünler:** makinenin ürettiği her ürün/model için **bu makinedeki ideal çevrim süresini** (saniye) girin. Performans ve OEE bu olmadan hesaplanmaz. Gerekirse **Vardiyalar** ve **Duruş nedenleri** de güncellenir.

## 11. Kullanıma alma

- **Vardiya planı** ekranında hattın/tekil makinenin hangi vardiyalarda üretim yapacağını girin (hücreleri sürükleyip çalışma düzeni seçin; kalıcı düzen için *Süresiz*). Plan girilmemiş günlerde fabrikanın bütün vardiyaları planlı sayılır; vardiyası olmayan zamandaki duruşlar kayıp sayılmaz.

- Operatörler **Operatör ekranı**nda makineyi seçer (tablet bunu hatırlar), iş emrini başlatır, duruşlara neden girer, hurda girer.
- **İş emri olmadan yapılan üretimde performans ve OEE hesaplanmaz** (ideal hız bilinmez); ekranlar bunu belirtir.

---

## Örnek: Mekanik makinesi (ilk saha makinesi)

| Konu | Karar / bilgi | Durum |
|---|---|---|
| PLC | S7-1500, `192.168.10.1`, port 102, rack/slot 0/1 | ✓ |
| Edge | HUBBOX `10.146.168.19:1880`, Node-RED 4.1.3, `node-red-contrib-s7` | ✓ (kontrol kurumsal ağdan yapılacak) |
| DB | `DB200`, optimize edilmemiş | ✓ |
| Yapı | 7 istasyon, parça istasyonlardan **sırayla** geçer → **tek makine** | ✓ |
| Üretim adedi | 7. istasyonun `sonsuzSayici` (UInt) → `DB200,WORD956` (örüntüye göre; tam DB tablosuyla doğrulanacak) | adres doğrulanacak |
| Çalışma durumu | 7. istasyonun `kosuBiti` (Bool) → `DB200,X952.2`, rol `running`, durum kaynağı `tag`. Her istasyonun kendi koşu biti var; hat çıkışı ölçü noktası seçildi (süre ve adet aynı istasyondan) | ✓ (adres doğrulanacak) |
| Hurda | Ayrı sayaç yok → **operatör girişi** | ✓ |
| İdeal çevrim süresi | Ortalama **19 sn** (modele göre değişebilir) | ✓ |
| `MODEL_ADI` (String, ofset 16.0) | Aktif modeli gösterir. İleride ürünün otomatik belirlenmesi için kullanılabilir (String okuma + model ↔ ürün eşleştirmesi gerekir) | sonraki adım |
| İstasyon koşu bitleri | 1–7. istasyonların `kosuBiti`'leri istasyon numarasıyla okunacak → **İstasyonlar** (darboğaz) analizi. 7. istasyonun biti aynı zamanda makinenin `running` tag'i. OEE'yi etkilemez | ✓ (karar 2026-10-21) |
| İstasyon giriş/çıkış sensörleri | **Sonra yeniden değerlendirilecek.** Okunursa istasyonun "parça bekliyor" (girişte parça yok) mu, yoksa "bloke" (çıkıştaki parça ilerleyemiyor) mu olduğu ayrılabilir; bu klasik darboğaz tespitidir. Bedeli: 7 yerine 21 sinyal, yani 1 sn okumada günde ~1,8 milyon telemetri satırı, 180 günlük saklamada ~330 milyon. Değerlendirirken okuma aralığını (ör. 2 sn) ve saklama süresini de gözden geçir. | ertelendi |

DB200 adres örüntüsü (her istasyon 10 bayt, 1. istasyon 892.0'dan başlar): `n`. istasyon için başlangıç = `892 + (n−1) × 10`; giriş sensörü `.0`, çıkış sensörü `.1`, koşu biti `.2`, sayaç `+4` (UInt).

| İstasyon | Giriş | Çıkış | Koşu biti | Sayaç |
|---|---|---|---|---|
| 1 | X892.0 | X892.1 | X892.2 | WORD896 |
| 2 | X902.0 | X902.1 | X902.2 | WORD906 |
| 3 | X912.0 | X912.1 | X912.2 | WORD916 |
| 4 | X922.0 | X922.1 | X922.2 | WORD926 |
| 5 | X932.0 | X932.1 | X932.2 | WORD936 |
| 6 | X942.0 | X942.1 | X942.2 | WORD946 |
| 7 | X952.0 | X952.1 | X952.2 | WORD956 |

(4–7. istasyonlar örüntüden hesaplanmıştır; tam DB tablosuyla doğrulanmalıdır.)
