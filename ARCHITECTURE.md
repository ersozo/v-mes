# IIoT & OEE Manufacturing Execution System (MES) — Mimari

> Sürüm: v1 (2026-10-19). İlk taslak `docs/ARCHITECTURE.v0-taslak.md` içinde saklanmaktadır.
> Bu dosya projenin tek referans kaynağıdır; kodla çelişen bir karar alındığında önce burası güncellenir.

---

## 1. Sistem Özeti

Uçtan uca bir Endüstriyel IoT veri toplama, canlı izleme ve OEE raporlama sistemi (monorepo).

```
 PLC (S7)  ──►  HUBBOX Connect X2  ──►  Node-RED  ──MQTT──►  EMQX  ──►  Ingestion (Node.js)
 (192.168.10.x)   (güvenli tünel)       (polling +            (UNS)        │  bulk insert
                                         normalize)             ▲          ▼
 PLC (S7, fabrika ağı) ──TCP 102──► Node-RED (sunucuda) ─────────┘   (§14.1)
                                                                     MS SQL Server (MES_DB)
                                                                           ▲        │
            React Web  ◄──── Socket.io (canlı) ──── Ingestion              │        │
                 │                                                         │        │
                 └──────── REST ────► Analitik API (FastAPI) ──────────────┘        │
                                           │                                        │
                                           └── Node-RED Admin API (akış deploy) ◄───┘
```

### 1.1. Kapsam (v1)
| Konu | Karar |
|---|---|
| PLC protokolü | **Yalnızca Siemens S7.** Akış üretici protokol bazında soyutlanır; Modbus/OPC UA sonradan "driver" olarak eklenir. |
| Çalışma durumu kaynağı | Makine bazında seçilir: **PLC durum tag'i** veya **sayaç hareketinden çıkarım** (eşik süresi ayarlanabilir). |
| Hurda kaynağı | Makine bazında seçilir: **PLC hurda sayacı** veya **operatör girişi**. |
| İdeal çevrim süresi | **Ürün × makine** eşleşmesinden; aktif iş emrinin ürününe göre uygulanır. |
| Yetkilendirme | JWT + roller: `admin`, `engineer`, `operator`, `viewer`. |
| Duruş & iş emri | Duruşlar otomatik açılır; operatör ekranından neden atanır. İş emirleri web arayüzünden yönetilir. |
| Test ortamı | Simülatör (gerçek S7 protokolü konuşan python-snap7 sunucusu) + fiziksel test PLC'si (S7-1200/1500). |

### 1.2. Kapsam dışı (v1)
Modbus/OPC UA, SSO/LDAP, çoklu fabrika (multi-tenant), ERP entegrasyonu, bakım (CMMS) modülü.

> **Karar (2026-11-16, 2026-11-18'de netleşti): fabrika seviyesi eklenecek.** Sistem bir beyaz eşya firmasının 7 fabrikasında kullanılacak. Her fabrikanın **kendi sunucusu** olur; tek istisna Buzdolabı 1 ve Buzdolabı 2'dir: ikisi aynı sunucuda çalışır ve kullanıcı yetkileri ortaktır. Bu yüzden bir kurulumda bir ya da iki fabrika bulunur: hiyerarşiye **Fabrika → Alan → Hat → Makine** seviyesi eklenir (bkz. §14, aşama 8), tek fabrikalı kurulumlarda bu seviye ekranda görünmez. Fabrika bazında yetkilendirme gerekmez (ayrı fabrikalar zaten ayrı sunucudadır); saat dilimi sunucu genelinde tek kalır (tüm fabrikalar Türkiye'de). Mekanik, Buzdolabı 2'ye aittir.

---

## 2. Teknoloji Yığını

| Katman | Teknoloji |
|---|---|
| Altyapı | Docker, Docker Compose, `.env` |
| Edge | Node-RED 5.0 + `node-red-contrib-s7` 3.1, HUBBOX Connect X2 arkasındaki PLC'ler |
| Broker | EMQX 5.8.9 — Apache 2.0 lisanslı son sürüm; 5.9+ BSL lisanslıdır (kullanıcı/şifre + topic ACL) |
| Ingestion & Real-time | Node.js 24 LTS (TypeScript), `mqtt`, `zod`, `mssql` (bulk API), `socket.io`, `pino` |
| Veritabanı | MS SQL Server 2022, veritabanı: `MES_DB` |
| Analitik API | Python 3.12, FastAPI, Pydantic v2, `pymssql`, `argon2-cffi`, `PyJWT` |
| Ön yüz | React + Vite + TypeScript, TailwindCSS, Recharts, Socket.io-client, Lucide-React, TanStack Query |
| Simülatör | Python 3.12, `python-snap7` 3.x S7 sunucusu (saf Python; native derleme gerektirmez) |
| Paket yönetimi | `pnpm` workspaces (TS projeleri), `uv` (Python) |

**Not (pymssql):** Sürücü senkron çalışır. FastAPI'de DB erişen endpoint'ler `async def` değil düz `def` olarak yazılır (FastAPI bunları threadpool'da çalıştırır) veya `run_in_threadpool` kullanılır.

---

## 3. Repo Yapısı

```
v-mes-2/
├── ARCHITECTURE.md
├── docker-compose.yml
├── .env.example
├── infra/
│   ├── emqx/              # ACL, kullanıcı bootstrap
│   └── nodered/           # settings.js (adminAuth), package.json (s7 node'ları)
├── db/
│   ├── migrations/        # Sıralı, idempotent T-SQL dosyaları (V001__init.sql ...)
│   └── seed/              # Geliştirme verisi
├── packages/
│   └── contracts/         # Paylaşılan zod şemaları + JSON Schema export (Python tarafı bundan üretilir)
├── apps/
│   ├── ingestion/         # MQTT → MSSQL, durum makinesi, Socket.io
│   ├── api/               # FastAPI: CRUD, OEE, akış üretici, auth
│   ├── web/               # React
│   └── simulator/         # S7 sunucu simülatörü
└── docs/
```

---

## 4. UNS (Unified Namespace) — ISA-95 Topic Standardı

```
{site_slug}/{area_slug}/{machine_code}/telemetry   # periyodik tag değerleri (QoS 1)
{site_slug}/{area_slug}/{machine_code}/status      # edge bağlantı durumu, retained (QoS 1)
{site_slug}/_edge/{edge_id}/heartbeat              # Node-RED canlılık sinyali (QoS 0)
{site_slug}/_meter/{meter_code}/telemetry | status  # enerji analizörü (§14.3)
```

Örnekler: `buzdolabi/mekanik-1/yp-01/telemetry`, `buzdolabi/montaj-2/line-04/status`, `buzdolabi/_edge/sunucu/heartbeat`.

- **Kök fabrikadır** (`sites.slug`); sabit bir önek yoktur. Federasyonda (fabrika sunucularından merkeze köprü) topic'ler çakışmaz, ACL fabrika bazında yazılabilir.
- **Alan** (`areas.slug`) kurulum içinde benzersizdir. Adlandırma: bölüm + fabrika numarası (`mekanik-1` = Buzdolabı 1 Mekanik İmalat, `boyahane-2`).
- **Hat topic'te yoktur.** Makine kodu kurulum genelinde benzersiz olduğundan hat gereksizdir; hat yalnızca planlama/raporlama birimidir. Makine başka hatta taşındığında topic değişmez; fabrika veya alan kısa adı değişirse ilgili akışlar yeniden dağıtılmalıdır.
- **Makine kodu** (`machine_code`) kurulum genelinde benzersiz ve değişmezdir: tür kısaltması + fabrika genelinde sıralı numara (`yp-01`, `tf-01`, `line-01`).
- Slug'lar: küçük harf, `[a-z0-9-]`. `_edge` ve `_meter` segmentleri slug kuralına uymadığı için alan adıyla çakışmaz.
- **Heartbeat fabrika başınadır:** edge'e fabrika atanmaz; edge, makinesi olan her fabrika için ayrı bir heartbeat yayınlar (sunucudaki yerel edge birden fazla fabrikaya hizmet edebilir). Makinesi olmayan edge sinyal yayınlamaz.
- Ingestion aboneliği: `+/+/+/telemetry`, `+/+/+/status`, `+/_edge/+/heartbeat`. Analizör topic'leri ilk iki kalıba uyar; ayrı abonelik açılmaz (mesajlar iki kez gelirdi).
- Topic'teki fabrika/alan kayıtla, payload'daki `machine_code` topic'le uyuşmazsa mesaj reddedilir (dead-letter). Heartbeat, edge'in o fabrikada makinesi yoksa; analizör mesajı, analizör o fabrikada kayıtlı değilse reddedilir.

### 4.1. Payload Sözleşmesi (`packages/contracts`)

```jsonc
// telemetry
{
  "v": 1,                              // şema sürümü
  "machine_code": "cnc-01",
  "ts": "2026-10-19T08:15:30.120Z",    // ISO-8601, UTC, Node-RED okuma zamanı
  "tags": { "total_count": 15230, "scrap_count": 12, "running": 1, "spindle_temp": 41.7 }
}

// status (retained)
{ "v": 1, "machine_code": "cnc-01", "ts": "...", "online": false, "error": "ECONNRESET" }
```

Tag değerleri sayı veya boolean'dır (boolean → 0/1 olarak saklanır). Sözleşme zod ile tanımlanır, JSON Schema'ya export edilir ve Python tarafında Pydantic modelleri buradan üretilir.

---

## 5. Veritabanı (`MES_DB`)

**Genel kurallar**
- Tüm zaman damgaları **UTC**, tip `datetime2(3)`. Vardiya/rapor hesapları `plant_settings.timezone` (ör. `Europe/Istanbul`) ile yerel saate çevrilir.
- Şema değişiklikleri yalnızca `db/migrations` üzerinden; uygulanan sürümler `dbo.schema_migrations` tablosunda izlenir.

### 5.1. Ana Veri (Master Data)
| Tablo | Önemli alanlar |
|---|---|
| `sites` | `id`, `slug` (UNS topic'inin kökü, ör. `buzdolabi`), `name` — fabrika |
| `areas` | `id`, `site_id`, `slug` (kurulum içinde benzersiz; UNS topic'inin ikinci seviyesi, ör. `mekanik-1`), `name` — fabrikası sonradan değişmez |
| `lines` | `id`, `area_id`, `slug`, `name`, `is_standalone` (tekil makine: en fazla bir makineli hat; ekranda hat seviyesi gizlenir) |
| `edges` | `id`, `code` (heartbeat topic'indeki edge_id), `name`, `nodered_url`, `is_active` |
| `machines` | `id`, `line_id`, `code`, `name`, `is_active`, `state_source` (`tag` \| `counter`), `counter_idle_seconds`, `scrap_source` (`plc` \| `manual`) |
| `machine_plc_configs` | `machine_id`, `edge_id` (PLC'yi okuyan edge), `protocol` (`s7`), `host`, `port`, `rack`, `slot`, `poll_ms`, `tags_json`, `updated_at` |
| `products` | `id`, `code`, `name` |
| `product_machine_rates` | `product_id`, `machine_id`, `ideal_cycle_seconds` |
| `shifts` | `id`, `site_id`, `name` — vardiyanın kalıcı kimliği |
| `shift_versions` | `shift_id`, `valid_from` (NULL → başlangıçtan beri), `start_local`, `end_local`, `days_mask` — "şu tarihten itibaren geçerli" saatler; gece yarısını aşan vardiya desteklenir |
| `planned_stop_definitions` | Mola/yemek gibi tekrarlı planlı duruşlar (vardiya sürümüne bağlı) |
| `work_patterns`, `work_pattern_shifts` | Çalışma düzeni: fabrikanın vardiyalarından seçilmiş adlı küme ("1 vardiya", "3 vardiya"; boş → üretim yok) |
| `line_plans` | `line_id`, `pattern_id`, `start_date`, `end_date` (NULL → süresiz), `created_by` — hat planı; aralıklar çakışmaz |
| `downtime_reasons` | `id`, `code`, `name`, `category` (`unplanned` \| `planned` \| `changeover` …), `parent_id`, `color` (isteğe bağlı palet anahtarı; NULL → kategori rengi) |
| `machine_fault_codes` | `machine_id`, `code` (≠ 0), `plc_text` (TIA'daki açıklama), `reason_id` (NULL = henüz bir nedene bağlanmadı; neden silinirse NULL olur) — makineye özel PLC arıza kodu → duruş nedeni listesi (§14.2) |
| `users` | `id`, `username`, `password_hash` (argon2), `role`, `is_active` |

**`tags_json` yapısı** (her eleman):
```json
{ "name": "total_count", "address": "DB1,DINT2", "role": "total_count", "unit": "pcs" }
```
`role` değerleri: `total_count`, `scrap_count`, `running` (durum), `state_code`, `fault_code` (arıza kodu; 0 = arıza yok, yalnızca duruş nedenini belirler, §14.2), `process` (serbest analog/dijital değer). Bir makinede `total_count` zorunludur; `state_source = 'tag'` ise `running` veya `state_code`, `scrap_source = 'plc'` ise `scrap_count` zorunludur. Adres formatı `node-red-contrib-s7` sözdizimini izler (`DB<no>,<TİP><bayt>[.<bit>]`; tipler X, BYTE, INT, WORD, DINT, DWORD, REAL, LREAL). v1'de yalnızca DB adresleri desteklenir. Sayaç rolleri yalnızca DINT/DWORD/WORD/LREAL olabilir: işaretli INT taşınca negatife düşer ve sıfırlanmadan ayırt edilemez; REAL ~16,7 milyondan sonra +1 artışları kaybeder. **LREAL** sürücüde yoktur: akış üreticisi aynı 8 baytı `DB<no>,BYTE<bayt>.8` olarak okutur, normalize fonksiyonu big-endian double olarak çözer, sayaç rollerinde en yakın tam sayıya yuvarlar; LREAL'i olmayan makinelerin akışı değişmez. Kurallar `packages/contracts/src/plc.ts` içindedir.

### 5.2. Operasyonel Veri
| Tablo | Önemli alanlar |
|---|---|
| `production_orders` | `id`, `order_no`, `product_id`, `machine_id`, `target_qty`, `status` (`planned` \| `running` \| `paused` \| `done` \| `cancelled`), `started_at`, `ended_at`. Makine başına tek `running` iş emri (filtreli unique index). |
| `production_order_runs` | İş emrinin gerçekten çalıştığı aralıklar (duraklat/devam). Performance hesabında hangi zamanda hangi ürünün geçerli olduğunu belirler. |
| `machine_state_intervals` | `machine_id`, `state` (`running` \| `stopped` \| `offline`), `start_ts`, `end_ts` (açık aralıkta NULL) |
| `downtime_logs` | `id`, `machine_id`, `start_ts`, `end_ts`, `reason_id` (NULL = atanmamış), `reason_source` (`plc` \| `operator`; neden boşsa NULL), `plc_fault_code` (duruş için seçilen ham PLC kodu; operatör nedeni değiştirse de korunur), `assigned_by`, `note` |
| `manual_scrap_entries` | `machine_id`, `production_order_id`, `ts`, `qty`, `reason`, `entered_by` |

### 5.3. Zaman Serisi
| Tablo | Açıklama |
|---|---|
| `machine_telemetry` | Ham veri, **long format**: `machine_id int`, `tag_name varchar(64)`, `ts datetime2(3)`, `value float`. `CLUSTERED COLUMNSTORE INDEX`, aylık partition. |
| `counter_deltas_1m` | Dakikalık sayaç artışları: `machine_id`, `bucket_ts`, `role` (`total_count`, `scrap_count`; veri kesintisi sonrası zamanı bilinmeyen artış `total_gap`, `scrap_gap`), `delta`. Ingestion tarafından yazılır; OEE sorguları buradan beslenir. Rowstore, `(machine_id, bucket_ts)` clustered. |
| `counter_state` | Makine × sayaç rolü için son değer. Ingestion yeniden başladığında fark hesabına buradan devam eder. |
| `ingest_dead_letters` | Doğrulamadan geçemeyen mesajlar (topic, payload, hata, ts). 7 gün saklanır. |

**Columnstore bakımı:** Ingestion küçük batch'ler yazdığı için satırlar önce delta store'a düşer. Gece çalışan bir job `ALTER INDEX ... REORGANIZE` ile kapalı rowgroup'ları sıkıştırır. Ham telemetri için saklama süresi `plant_settings.raw_retention_days` (varsayılan 180 gün) ile partition switch-out yöntemiyle temizlenir; `counter_deltas_1m` süresiz tutulur.

---

## 6. Ingestion Servisi (`apps/ingestion`)

1. **Doğrulama:** Her mesaj zod ile doğrulanır; topic ↔ payload tutarlılığı kontrol edilir. Hatalı mesaj → `ingest_dead_letters`.
2. **Tamponlama:** Satırlar bellekte biriktirilir; **1 sn veya 5.000 satır** (hangisi önce gelirse) dolunca `mssql` bulk insert ile yazılır. Yazma başarısızsa üstel geri çekilmeyle yeniden denenir; tampon üst sınırı aşılırsa en eski veri atılır ve metrik/log üretilir.
3. **Sayaç farkları (diferansiyel hesap):** Her makine × sayaç rolü için son değer bellekte tutulur ve `counter_state` tablosuna yazılır (servis açılışında buradan yüklenir).
   - `d = yeni − önceki`
   - `d ≥ 0` → artış olarak eklenir.
   - `d < 0` → **sayaç sıfırlanması/taşması** kabul edilir; artış = `yeni` (sıfırdan yeniden saydığı varsayılır) ve olay loglanır.
   - Farklar dakikalık kovalara toplanıp `counter_deltas_1m` tablosuna upsert edilir.
   - Önceki okumadan bu yana `COUNTER_GAP_SECONDS`'tan uzun süre geçmişse (edge bağlantısı yoktu) artış `*_gap` türüyle yazılır (bkz. §9).
   - Böylece raporlarda `SUM(ham sayaç)` veya `max − min` hiçbir zaman kullanılmaz; sıfırlanmalar ve pencere sınırları doğru ele alınır.
4. **Durum makinesi:** Makine bazında `running` / `stopped` / `offline` hesaplanır.
   - `state_source = 'tag'`: `running` tag'i (0 dışı = çalışıyor). Yoksa `state_code` (yalnızca `1` = çalışıyor; `0` beklemede, diğer kodlar arıza/duruş nedeni). İkisi birden varsa `running` önceliklidir.
   - `state_source = 'counter'`: `total_count` son `counter_idle_seconds` saniyedir artmadıysa `stopped`.
   - `offline`: `status.online = false` veya `3 × poll_ms` (min. 30 sn) boyunca telemetri gelmemesi.
   - Her geçişte `machine_state_intervals` kapatılır/açılır. `running → stopped` geçişinde `downtime_logs`'a nedeni boş bir kayıt açılır; tekrar `running` olunca kapatılır.
   - Mikro duruşlar: `plant_settings.min_downtime_seconds` (varsayılan 60 sn) altındaki duruşlar downtime kaydı açmaz ama durum aralığında görünür (Performance kaybına yansır).
   - **PLC arıza kodu** (§14.2): makinede `fault_code` tag'i varsa değişimleri bellekte tutulur. Duruş kaydı açılırken `[başlangıç − FAULT_PRE_SECONDS, başlangıç + FAULT_POST_SECONDS]` (varsayılan 5 / 30 sn; sonrası en fazla `min_downtime_seconds`) penceresinde **başlayan** ilk sıfır dışı kod, yoksa duruş anında hâlâ aktif olan (daha önce başlamış) kod `plc_fault_code` olarak yazılır. Neden aynı `INSERT`'te `machine_fault_codes`'tan atanır (`reason_source = 'plc'`; pasif neden atanmaz); eşlenmemişse neden boş kalır. Duruş sırasında gelen sonraki kodlar nedeni değiştirmez.
5. **Canlı yayın (Socket.io):** Bağlantı JWT ile doğrulanır (`handshake.auth.token`; HS256, `JWT_SECRET` API ile paylaşılır; zorunlu claim'ler: `sub`, `role`, `type: "access"`). İstemci `subscribe { room }` ile `plant`, `line:{id}` veya `machine:{id}` odalarına katılır. Bağlanınca `snapshot` (tüm makinelerin durumu + son telemetri + edge durumu) gönderilir. Canlı olaylar: `telemetry` (makine başına en fazla 1/sn), `state`, `downtime_opened`, `downtime_closed`, `edge`.
6. **Sağlık:** `GET /health` → MQTT/DB bağlantısı, tampon boyutu, son yazım zamanı, reddedilen/tekrarlanan mesaj sayıları.

---

## 7. Edge Katmanı: Cihaz Kaydı ve Akış Üretimi

### 7.1. İş Akışı
1. **Kayıt/Güncelleme:** Web arayüzü (Zero-Code PLC konfigüratörü) veya REST API ile makine, bağlantı ve tag bilgileri girilir. API adres sözdizimini ve zorunlu rolleri doğrular.
2. **Doğrulama:** `POST /api/machines/{id}/plc/validate` kaydetmeden doğrular (adres sözdizimi, rol-tip uyumu, zorunlu roller, çakışan adres uyarıları); konfigüratördeki anlık geri bildirim içindir. Adresler kanonik biçimde saklanır (`db1,di4` → `DB1,DINT4`).
   - **Bağlantı testi** (`POST /api/plc/test`, gövde: formdaki PLC ayarları; kaydetmek gerekmez): edge'in Node-RED'i üzerinden tek seferlik okuma. Edge'e geçici bir `mes-test-{zaman}-{rastgele}` sekmesi dağıtılır (aynı `s7 endpoint` ayarları, 500 ms döngü, MQTT yok); değerler, S7 durumu ve hatalar (catch) sekmenin flow context'ine yazılır, API bunları Admin API'den (`GET /context/flow/{sekme}`) okur ve sekmeyi kaldırır. Diğer sekmeler yeniden başlamaz. Teşhis: ulaşılamıyor (bağlantı zaman aşımı, ~10 sn), bağlantı reddedildi, yol yok, PUT/GET/erişim izni, geçersiz adres veya DB yok (ilk hatalı adres tag adıyla), veri tipi, istek zaman aşımı. Ulaşılamayan PLC'de test ~30 sn sürer: bağlanmaya çalışan sekmeyi durdurmak Node-RED'in kapanma zaman aşımını (15 sn) bekler; bu yüzden deploy istekleri 60 sn bekler. Aynı edge'de testler sırayla çalışır; yarıda kalan test sekmesi sonraki testte (2 dk'dan eskiyse) veya normal dağıtımda silinir.
3. **Edge'ler:** Her makinenin PLC'si bir edge tarafından okunur (`dbo.edges`, atama `machine_plc_configs.edge_id`). İki tür vardır (`edges.kind`, §14.1): `hubbox` (eski makineler; makine başına bir HUBBOX gateway'i) ve `local` (sunucudaki compose Node-RED'i; PLC'yi fabrika ağından doğrudan okur, kurulumda en fazla bir tane). Edge'ler arayüzden kaydedilir (kod, ad, tür, HUBBOX'ta Node-RED adresi; kod ve tür değiştirilemez). Node-RED kimlik bilgileri türe göre `.env`'den gelir: HUBBOX'lar için ortak `EDGE_NODERED_USER/PASSWORD`, yerel edge için `NODERED_ADMIN_USER/PASSWORD`. Her edge için salt okunur **uyumluluk kontrolü** vardır (erişim, kimlik doğrulama, Node-RED ve `node-red-contrib-s7` sürümü, mevcut sekmeler/S7 bağlantıları).
4. **Akış üretimi:** Her edge için ayrı üretilir: edge'e atanmış makineler hatlarına göre gruplanır ve her hat için bir Node-RED sekmesi (flow tab) üretilir; edge yalnızca kendi makinelerini okur. Sekme ID'leri deterministiktir (`mes-line-{line_id}`, `mes-edge-{edge_kodu}`), böylece yeniden üretimde aynı sekme güncellenir. MQTT bağlantısı edge türünden gelir: HUBBOX'ta ortam değişkenleri yönetilemediği için bilgiler akışa yazılır (`inline`, `FLOW_MQTT_*`, TLS 8883; şifre Node-RED credential deposunda, değişikliği HMAC parmak iziyle farkta görünür). Yerel edge Node-RED'in kendi ortam değişkenlerini kullanır (`env`, Docker iç ağında 1883, TLS yok). Bir türün ayarı eksikse yalnızca o türdeki edge'lerin planı/kontrolü hata verir.
   - Makine başına: `s7 endpoint` (config), `s7 in` (tüm değişkenler, `poll_ms`), normalizasyon `function` (payload sözleşmesini üretir), `mqtt out`.
   - Makine başına durum izleme: `s7 in` düğümünün durum değişiklikleri (`status` düğümü) ve ilk başarılı okuma, `status` topic'ine retained olarak yayınlanır. (S7 düğümünün ilk durum olayı akış başlarken kaçabildiği için normalize fonksiyonu da ilk okumada `online: true` yayınlar.)
   - Heartbeat ayrı bir edge sekmesindedir (`mes-edge-{edge_id}`): `inject` (10 sn) → edge'in makinesi olan her fabrika için `{site}/_edge/{edge_id}/heartbeat`.
   - MQTT kullanıcı bilgileri akışa `${MQTT_USER}` / `${MQTT_PASSWORD}` ortam değişkeni referansı olarak yazılır; şifreler akış JSON'ına ve API'ye girmez.
5. **Önizleme:** `GET /api/flows/preview` — edge başına mevcut durumla fark (eklenen/değişen/silinen sekmeler) ve erişilemeyen edge'ler.
6. **Deploy (sıfır kesinti):** `POST /api/flows/deploy[?edge_id=]` (yalnızca `admin`/`engineer`). Her edge bağımsızdır: erişilemeyen bir edge diğerlerinin dağıtımını engellemez; sonuç ve geçmiş edge başına tutulur.
   - Mevcut akış `GET /flows` (API v2, `rev` ile) okunur; `mes-` önekli yönetilen sekmeler/düğümler yenileriyle değiştirilir, kullanıcının sekmelerine dokunulmaz.
   - Sonuç **`POST /flows`** ile `Node-RED-Deployment-Type: flows` başlığı ve okunan `rev` ile gönderilir. Node-RED yalnızca içeriği değişen sekmeleri yeniden başlatır; diğer hatların PLC bağlantıları kopmaz. Arada başkası deploy ettiyse `409` döner ve işlem tekrarlanır.
   - (`POST /flow` kullanılmaz: Node-RED verilen sekme ID'sini yok sayıp yeni ID üretir; deterministik ID'ler bozulur.)
   - Değişiklik yoksa deploy atlanır. Artık aktif olmayan hatların sekmeleri aynı işlemde kaldırılır.
   - İçeriği değişmeyen sekmeler için Node-RED'in mevcut düğümleri aynen geri gönderilir. Yeni üretilen düğümler credentials içerdiği için Node-RED onları (aynı değerle bile) değişmiş sayar ve o sekmenin MQTT bağlantısını yeniden kurar; bu yöntemle yalnızca gerçekten değişen hat etkilenir.
   - Kalıcılık Node-RED'in kendi `flows.json` dosyası üzerinden sağlanır; ayrıca dosyaya yazılmaz.
   - Her deploy `flow_deployments` tablosuna (kim, ne zaman, özet, sonuç) kaydedilir.

### 7.2. S7 PLC Gereksinimleri (S7-1200/1500)
- Okunan DB'lerde **"Optimized block access" kapalı** olmalı (mutlak adresleme için).
- CPU ayarlarında **"Permit access with PUT/GET communication" açık** olmalı.
- Rack/slot: S7-1200/1500 için genelde `0/1`, S7-300 için `0/2`.

### 7.3. Tanım Dosyası (dışa / içe aktarma)

Kurulumun konfigürasyonu taşınabilir bir JSON dosyasıdır (`mes_api/tanimlar`). Amaç: veritabanı bilerek sıfırlandığında (şema geçişi, kod/kısa ad değişikliği) tanımları elle yeniden girmemek. Veritabanı yedeğinin yerine geçmez: yedek her şeyi (üretim verisi dahil) eski haliyle geri getirir; tanım dosyası yalnızca konfigürasyonu taşır ve elle düzenlenebilir.

- **İçerik** (`"format": "vmes-tanimlar", "version": 1`): fabrika ayarları; edge'ler (yerel edge'in adresi yazılmaz); duruş nedenleri (üst neden, renk); fabrikalar → vardiyalar (sürümler ve molalarıyla), çalışma düzenleri, alanlar → hatlar (hat planı) → makineler (PLC bağlantısı, tag'ler, arıza/alarm kodu listesi); ürünler ve çevrim süreleri. **Girmeyenler:** kullanıcılar, üretim/operasyon verisi, dağıtım geçmişi. Edge şifreleri zaten `.env`'dedir.
- **Referanslar** veritabanı kimliğiyle değil kod / kısa ad / adla verilir (`"edge": "hubbox-beretta"`, `"reason": "ARIZA-HID"`, plan → düzen adı, çevrim süresi → makine kodu). Dosyada bir kodu değiştirmek içe aktarmayı bozmaz. Bilinmeyen alan reddedilir (yazım hatası sessizce yok sayılmaz).
- **Dışa aktarma:** Tanımlar → *Tanım dosyası* (yalnızca yönetici; dosyada PLC IP adresleri ve ağ yapısı var) veya sunucuda `python -m mes_api.tanimlar export`. Çıktı deterministiktir. `scripts/reset-database.sh` silmeden önce dosyayı `tanimlar/` altına yazar; yazamazsa silmez.
- **İçe aktarma yalnızca boş kuruluma** yapılır (alan, edge, vardiya, düzen, ürün, duruş nedeni yoksa; migration'ın açtığı boş "Fabrika 1" dosyadaki fabrikalarla değişir). Önce önizleme: kayıt sayıları ve hatalar (yol, liste indeksi yerine kaydın koduyla: `sites[buzdolabi].areas[mekanik-2]…`). Alan kuralları API modelleriyle aynıdır; ayrıca kayıtlar arası kurallar denetlenir (benzersizlik, referanslar, tekil makine, zorunlu tag rolleri, plan çakışması, tek yerel edge, neden döngüsü). Yazım tek işlemdir; hata varsa hiçbir şey yazılmaz. İçe aktarma akış dağıtmaz.
- **Makine dosyası** (`"format": "vmes-makine"`): tek makinenin PLC ayarları, tag'leri ve arıza kodları. Konfigüratörde *Dosyaya aktar* / *Dosyadan yükle* (forma doldurur; kaydetmek kullanıcıdadır; edge kodla eşlenir). Arıza kodu içe aktarma aynı dosyayı kabul eder (duruş nedenleri koduyla eşlenir; bu kurulumda olmayanlar boş kalır). Başka kurulumdaki veya aynı tipteki makineyi kopyalamak içindir.
- Uç noktalar: `GET /api/admin/tanimlar/export`, `POST /api/admin/tanimlar/import` (`apply=false` önizleme, `apply=true` yazım), `GET /api/machines/{id}/tanim`.

---

## 8. Ağ, HUBBOX ve Güvenlik

- PLC'lere iki yoldan erişilir (§14.1). Eski makinelerin PLC'leri izole makine ağındadır (`192.168.10.x`) ve dışarıya kapalıdır; Node-RED bu ağa yalnızca HUBBOX Connect X2'nin sağladığı tünel/rota üzerinden erişir. Yeni makinelerin PLC'leri fabrika ağında benzersiz IP'lidir; sunucudaki Node-RED onlara TCP 102 ile bağlanır (bağlantıyı yalnızca sunucu başlatır). PLC'ye yazma yapılmaz; sistem **salt okunurdur**.
- **Edge watchdog:** Ingestion heartbeat'i izler; `edge_heartbeat_timeout_seconds` (30 sn) boyunca heartbeat gelmezse `edge` olayıyla arayüzde uyarı gösterilir. Makinelerin `offline` durumu ise makine bazında belirlenir (status mesajı veya telemetri zaman aşımı); böylece edge'in tamamen düşmesi ile tek bir PLC'nin kopması ayırt edilir.
- **EMQX:** Anonim erişim kapalı. Servis başına kullanıcı ve ACL: Node-RED yalnızca UNS kalıplarına (`+/+/+/telemetry`, `+/+/+/status`, `+/_edge/+/heartbeat`) yayın yapabilir; ingestion yalnızca bu kalıplara abone olabilir. Diğer topic'lere yayın bağlantıyı keser. Üretimde TLS (8883).
- **Node-RED:** `adminAuth` açık; editör ve Admin API yalnızca iç ağdan erişilebilir. API servisi Admin API'ye servis hesabıyla bağlanır.
- **Uygulama yetkileri:**

| İşlem | admin | engineer | operator | viewer |
|---|:-:|:-:|:-:|:-:|
| Kullanıcı yönetimi | ✓ | | | |
| Makine / PLC konfigürasyonu, akış deploy | ✓ | ✓ | | |
| Ürün, vardiya, duruş nedeni tanımları | ✓ | ✓ | | |
| İş emri başlat/bitir, duruş nedeni ata, hurda gir | ✓ | ✓ | ✓ | |
| Canlı izleme ve raporlar | ✓ | ✓ | ✓ | ✓ |

- JWT: kısa ömürlü access token (15 dk, HS256; claim'ler `sub`, `name`, `role`, `type: "access"`) + refresh token (httpOnly, `SameSite=Strict`, `path=/api/auth` çerezi; veritabanında yalnızca SHA-256 hash'i saklanır).
  - Refresh token her kullanımda yenilenir (rotasyon). Kullanılmış bir token tekrar gelirse çalınmış sayılır ve kullanıcının tüm oturumları kapatılır.
  - Rol değişikliği, şifre değişikliği ve pasifleştirme mevcut oturumları kapatır. Sistemde en az bir aktif admin kalması zorunludur.
  - Kullanıcı adı başına kaba kuvvet koruması: 5 hatalı denemeden sonra 60 sn kilit. Şifre politikası: en az 10 karakter, büyük/küçük harf ve rakam.
  - Sistemde hiç kullanıcı yoksa API ilk açılışta `ADMIN_USERNAME` / `ADMIN_PASSWORD` ile admin hesabı oluşturur.
- Şifreler argon2id ile saklanır.
- Gizli bilgiler yalnızca `.env` / Docker secrets içinde tutulur, repoya girmez.

---

## 9. OEE Hesaplama İlkeleri

Tüm bileşenler **0–1 arası oran** olarak hesaplanır; yalnızca arayüzde yüzde olarak gösterilir.

```
Vardiya Süresi    = Pencere ∩ vardiya aralıkları (gelecek hariç)
Planlı Süre       = Vardiya süresi − planlı duruş tanımları − "planned" kategorili duruşlar − verisiz süre
Çalışma Süresi    = Planlı Süre − plansız duruşlar (unplanned + changeover + nedeni atanmamış)

Availability (A)  = Çalışma Süresi / Planlı Süre
Performance  (P)  = Σ (ideal_cycle_seconds × adet) / (Çalışma Süresi − hızı bilinmeyen çalışma)   # ürün değişimlerine göre parça parça
Quality      (Q)  = İyi Adet / Toplam Adet,   İyi Adet = Toplam − Hurda
OEE               = A × P × Q
```

- **Kullanılabilirlik kaybı yalnızca kayıtlı duruşlardan** (`downtime_logs`, ≥ `min_downtime_seconds`) gelir. Mikro duruşlar çalışma süresinde kalır ve performans kaybı olarak görünür.
- **Nedeni atanmamış duruşlar** plansız sayılır (operatör neden atayana kadar). Operatör "planned" kategorili bir neden atarsa o süre planlı süreden düşülür.
- **Hat vardiya planı** (`line_plans`): planlama birimi hattır (tekil makine tek makineli hattır); makineler hattının planını kullanır. Bir vardiya örneği, **başladığı yerel günü** kapsayan plan kaydının düzeninde varsa planlıdır; o günü kapsayan kayıt yoksa fabrikanın bütün vardiyaları planlıdır. Hattın vardiyası olmayan zamandaki duruş kayıp sayılmaz, Pareto'ya girmez (`excluded_*` olarak bildirilir) ve operatörden neden beklenmez (`off_plan`).
- **Geçmiş korunur:** her gün için o gün geçerli vardiya sürümü (`shift_versions.valid_from`) ve plan kaydı kullanılır. Varsayılan düzen, bitiş tarihi olmayan plan kaydıdır (değiştirmek de tarihlidir). Başlamış bir planda kullanılan düzenin vardiyaları değiştirilemez (409; yeni düzen oluşturulur). Geçmiş tarihli plan/sürüm değişikliği mümkündür, arayüz uyarır.
- **Fabrikalar:** her hat yalnızca kendi fabrikasının vardiyalarını kullanır. Birden çok fabrikayı kapsayan raporda "Bu vardiya" ön ayarı ve vardiya gruplaması fabrika seçimi ister (422); canlı özet her fabrikayı kendi mevcut vardiyasıyla hesaplar.
- **Veri kesintisinden sonraki sayaç artışı** (edge bağlantısı yokken PLC saymaya devam eder): önceki okumadan bu yana `COUNTER_GAP_SECONDS`'tan (varsayılan 300) uzun süre geçmişse ingestion artışı `total_gap` / `scrap_gap` türüyle yazar. Hangi dakikada üretildiği bilinmediği için OEE'ye girmez (yoksa bütün kesinti üretimi bağlantının geldiği dakikaya yığılıp performansı şişirir); `gap_count` ve uyarı olarak raporlanır. Üretim raporu ve iş emri ilerlemesi bu adetleri sayar.
- **Verisiz süre** (vardiya içinde hiç durum aralığı olmayan zaman; ör. ingestion veya edge kapalıyken) makineye ne kayıp ne kazanç yazılır: planlı süreden düşülür, `no_data_seconds` olarak raporlanır ve uyarı üretilir.
- **Adetler** yalnızca `counter_deltas_1m` toplamından gelir (bkz. §6.3). Dakika kovası, başlangıcı planlı sürede ise OEE'ye dahildir; planlı süre dışındaki üretim `off_plan_count` olarak ayrıca raporlanır. Hurda: `scrap_source = 'plc'` ise sayaç farkı, `manual` ise `manual_scrap_entries` toplamı (toplam adetle sınırlı).
- **İdeal çevrim süresi**, ilgili dakikada makinede çalışan iş emrinin (`production_order_runs`) ürününe göre `product_machine_rates` tablosundan alınır. İş emri olmadan veya çevrim süresi tanımsız üretilen adetler (`unattributed_count`) performansa girmez; üretildikleri "hızı bilinmeyen" dilimin (iş emri/çevrim süresi olmayan kesintisiz planlı süre) çalışma süresi de paydan düşülür (`unattributed_run_seconds`) ve uyarı üretilir. Böylece iş emrinin geç başlatılması bütün vardiyanın P'sini silmez. Hızı bilinmeyen ama üretimsiz dilim paydada kalır (hız kaybıdır). Bütün çalışma süresi hızı bilinmeyen dilimdeyse Performance ve OEE `null` döner (sessizce 0 veya 1 yazılmaz). Kalite bütün adetlerle hesaplanır.
- Hiç üretim yoksa Quality tanımsızdır (`null`) ama OEE sıfırdır (P = 0).
- P > 1 çıkarsa değer raporlanır ve uyarı gösterilir; kırpılmaz.
- **Toplama** (hat/alan/fabrika, çok dönemli özet) süre ve adetlerin toplanmasıyla yapılır; makine oranlarının ortalaması alınmaz.
- **Kayıplar** (saniye): planlı süre → çalışma (kullanılabilirlik kaybı) → [iş emirsiz çalışma (`unattributed_seconds`, kayıp değil)] → net çalışma = Σ ideal × toplam (performans kaybı) → tam verimli = Σ ideal × iyi (kalite kaybı).
- **Dönemler** (`group_by`: hour, shift, day, week) fabrika yerel saatine göre ve yaz saati geçişlerine dayanıklı hesaplanır (yaz saati bitiş günü 25 saat).
- Hesaplar `apps/api` içindeki tek bir OEE modülünde yapılır; aynı fonksiyon hem rapor endpoint'lerini hem canlı vardiya özetini besler. Birim testleri sayaç sıfırlanması, gece yarısını aşan vardiya, iş emri değişimi ve veri boşluğu senaryolarını kapsar.

---

## 10. Analitik API (`apps/api`) — Uç Noktalar (özet)

```
POST   /api/auth/login | /api/auth/refresh | /api/auth/logout
CRUD   /api/sites, /api/areas, /api/lines, /api/machines, /api/products, /api/downtime-reasons, /api/users
GET    /api/hierarchy                   (alan → hat → makine ağacı; alanlar site_id taşır)
GET/POST /api/shifts?site_id            PUT /api/shifts/{id} (valid_from: o günden itibaren yeni sürüm; null → bütün geçmiş)
DELETE /api/shifts/{id}                 DELETE /api/shifts/{id}/versions/{vid} (sürümü geri al)
CRUD   /api/work-patterns?site_id       (başlamış planda kullanılan düzenin vardiyaları değişmez)
GET    /api/line-plans?from&to&site_id&line_id    POST /api/line-plans/apply (hatlar × aralık → düzen; kesişen kayıtlar bölünür)
PUT    /api/products/{id}/rates         GET/PATCH /api/settings
GET    /api/auth/me                     /api/docs (OpenAPI)
GET/PUT /api/machines/{id}/plc          POST /api/machines/{id}/plc/validate   POST /api/plc/test (bağlantı testi, §7.1)
GET    /api/machines/{id}/usage         DELETE /api/machines/{id} (geçmişi veya iş emri varsa 409 → pasifleştirin)
DELETE /api/machines/{id}?purge=true&confirm_code=<kod>   (yalnızca admin: hatalı yaratılmış makineyi bütün verisiyle siler;
                                        makine ≥ 60 sn önce pasifleştirilmiş olmalı — ingestion yazmayı bıraksın)
GET    /api/flows/preview               POST /api/flows/deploy        GET /api/flows/deployments
CRUD   /api/production-orders           POST /api/production-orders/{id}/start|pause|complete|cancel
GET    /api/downtimes?machine_id&line_id&from&to&unassigned
PATCH  /api/downtimes/{id}              (neden atama + not)
GET/POST /api/scrap                     DELETE /api/scrap/{id} (engineer+)
GET    /api/operator/machines/{id}      (aktif iş emri, kuyruk, nedeni atanmamış duruşlar — tek çağrı)

# Raporlar — ortak parametreler: scope=plant|site|area|line|machine, id, from/to (ISO-8601) veya
# preset=current_shift|today|yesterday|last_24h|last_7_days|this_week|this_month, format=json|csv
GET    /api/oee?group_by=none|hour|shift|day|week&breakdown=none|machine|line
GET    /api/oee/live                    (mevcut vardiya, makine başına; birden çok fabrikada `sites[]` her biri kendi vardiyasıyla)
GET    /api/reports/downtime-pareto     (azalan sıralı, kümülatif pay; "Nedeni atanmamış" dahil; vardiya dışında kalan süre `excluded_seconds`/`excluded_count`)
GET    /api/reports/state-timeline      (gantt: durum aralıkları + duruşlar + vardiyalar)
GET    /api/reports/production?group_by=...
GET    /api/telemetry?machine_id&tags&max_points (otomatik zaman kovası: avg/min/max/n)
```

- CSV çıktıları `;` ayraçlı ve UTF-8 BOM'ludur (Excel Türkçe karakterleri doğru açar).
- Tüm zaman damgaları UTC ISO-8601 (`Z`) döner; dönem etiketleri yerel saattir. Yanıtlar `window` alanında çözümlenen aralığı ve saat dilimini içerir.
- İş emri ilerlemesi: üretilen/hurda/iyi adet, hedefe oran ve kalan ideal süre, iş emrinin çalıştığı aralıklardaki sayaç farklarından hesaplanır. Bir makinede aynı anda tek iş emri çalışabilir.

Büyük zaman aralıklarında `/api/telemetry` ham veriyi doğrudan döndürmez; aralığa göre zaman kovalarında (`avg/min/max`) özetleyerek en fazla ~2.000 nokta döner.

---

## 11. Ön Yüz (`apps/web`)

### 11.1. Ekranlar
| Ekran | Rol | İçerik |
|---|---|---|
| **Canlı Panel** | herkes | Fabrika → alan → hat → makine kırılımı; makine kartlarında durum rengi, anlık hız, vardiya OEE'si, aktif iş emri, açık duruş süresi. Socket.io ile canlı. |
| **Makine Detayı** | herkes | Durum zaman çizelgesi (gantt), canlı tag grafikleri, vardiya OEE dağılımı, son duruşlar. |
| **Raporlar** | herkes | Bkz. §11.2. |
| **Operatör Ekranı** | operator+ | Tablete uygun, büyük dokunmatik butonlar: açık duruşa neden ata, iş emri başlat/bitir, hurda gir. Tek makine veya hat seçilerek sabitlenir. |
| **Vardiya Planı** | herkes (düzenleme engineer+) | Hat × gün takvimi; hücreler sürüklenerek seçilir, seçime çalışma düzeni atanır (süreli veya süresiz). |
| **PLC Konfigüratörü** | engineer+ | Fabrika → alan → hat/tekil makine ağacı, makine formu, tag tablosu (rol seçimi, adres doğrulama), bağlantı testi, akış önizleme (fark görünümü) ve deploy. |
| **Tanımlar** | engineer+ | Ürünler ve çevrim süreleri, vardiyalar (sürümlü) ve planlı duruşlar, çalışma düzenleri, duruş nedenleri. |
| **Kullanıcılar** | admin | Kullanıcı ve rol yönetimi. |

### 11.2. Raporlama Ekranları — Tasarım İlkeleri
Hedef: **etkileyici ama sade.** Her grafik tek bir soruyu net cevaplar; süs yerine veri öne çıkar.

**Grafik türü seçimi**
- Her rapor kartının köşesinde bir **grafik türü seçici** bulunur. Seçenekler verinin yapısına göre **filtrelenir**; anlamsız kombinasyonlar sunulmaz. Her kartta ayrıca **tablo görünümü** (erişilebilir eşdeğer), CSV indirme ve tam ekran vardır.

| Veri | Varsayılan | Seçilebilir türler |
|---|---|---|
| Zaman içinde OEE / A / P / Q | Çizgi (4 seri, tek eksen %0–100) | Alan (OEE), sütun (OEE), A / P / Q ayrı küçük grafikler |
| OEE özeti | KPI kartları + ilerleme çubuğu (OEE kahraman sayı) | — (tek sayı için grafik kullanılmaz) |
| Makine/hat karşılaştırması | Yatay sütun, OEE'ye göre sıralı | A / P / Q gruplu, tablo |
| Duruş nedenleri | Pareto: sıralı yatay sütun + kümülatif pay sütunu; %80'e kadar olanlar vurgulu | Ağaç harita, tablo |
| OEE kayıp dağılımı | Şelale (planlı → çalışma → net → tam verimli) | Yığılmış tek çubuk |
| Makine × saat/gün | Isı haritası (tek ton mavi, 7 sınıf) | Tablo |
| Durum geçmişi | Zaman çizelgesi (gantt) + duruş şeridi + mola bantları | — |
| Üretim adedi | Yığılmış sütun (iyi + hurda) | Çizgi, kümülatif alan |
| Proses tag'leri | Çizgi | Min–maks bandı, nokta |

- **Çift eksenli grafik kullanılmaz.** Klasik Pareto'daki "sütun + kümülatif % çizgisi" ve "sütun + çizgi birleşik" grafikleri iki farklı ölçeği üst üste bindirip olmayan bir ilişki izlenimi verdiği için yerine sırasıyla kümülatif pay sütunu ve küçük çoklu grafikler kullanılır. Farklı birimli tag'ler ayrı grafiklerde gösterilir.
- Seçilen grafik türü, filtreler ve zaman aralığı **URL'de** saklanır (paylaşılabilir bağlantı); son seçilen tür ayrıca kullanıcı tercihi olarak hatırlanır.

**Görsel dil**
- Renkler veri görselleştirme rehberinin **doğrulanmış referans paletinden** gelir (kategorik sıra renk körlüğüne göre doğrulanmıştır; sıra değiştirilmez). Seri rengi varlığa bağlıdır, sıraya değil.
- Durum renkleri tüm uygulamada sabit: çalışıyor = yeşil, duruyor = kırmızı, planlı duruş = mavi, bağlantı yok = gri, ürün/takım değişimi = sarı, nedeni girilmemiş = turuncu. Renk tek başına bilgi taşımaz; **her zaman ikon + etiketle** birlikte kullanılır.
- İnce işaretler (çizgi 2 px, çubuk ≤ 24 px, yuvarlatılmış uç), düz ve silik ızgara, yığın segmentleri arasında zemin rengi boşluk. Metin hiçbir zaman seri renginde değildir. 2+ seri varsa lejant her zaman vardır.
- Açık/koyu tema: koyu tema otomatik ters çevirme değil, aynı tonların koyu zemin için seçilmiş adımlarıdır. Sistem tercihi + kullanıcı seçimi (sistem / açık / koyu).
- Veri olmayan dönemler sıfırla doldurulmaz: ısı haritasında "planlı üretim / veri yok" taralı, "OEE hesaplanamadı" (ör. iş emri yok) ayrı işaretle gösterilir; karşılaştırmada çubuk yerine nedeni yazılır.
- Yenilemede iskelet yanıp sönmez; önceki çizim soluklaşarak korunur.

**Etkileşim**
- Üstte yapışkan, tek filtre çubuğu: kapsam (fabrika / alan / hat / makine), zaman aralığı (bu vardiya, bugün, dün, son 7 gün, bu ay, özel), dönem (saat / vardiya / gün / hafta).
- **Karşılaştırma modu:** KPI kartlarında aynı uzunluktaki önceki döneme göre puan farkı.
- Detaya inme: karşılaştırmada hat ↔ makine geçişi; Pareto çubuğuna tıklayınca o nedene ait duruş kayıtları; zaman çizelgesinde duruşa tıklayınca neden atama (operatör+).
- Her kartta CSV dışa aktarma ve tam ekran (Esc ile çıkış).

**Teknik**
- Recharts (çizgi, alan, sütun, şelale, ağaç harita); ısı haritası ve gantt özel HTML bileşenleridir. Tüm grafikler ortak `ChartCard` sarmalayıcısı (başlık, tür seçici, tablo görünümü, yükleniyor/boş/hata durumu, CSV, tam ekran) içinde kullanılır.
- Canlı veri Socket.io deposundan (`useSyncExternalStore`) gelir; REST verisi TanStack Query ile önbelleklenir. Access token yalnızca bellekte tutulur; sayfa yenilendiğinde refresh çereziyle oturum geri yüklenir.
- Ön yüz nginx konteynerinde sunulur; `/api` ve `/socket.io` aynı origin üzerinden API ve ingestion'a yönlendirilir (CORS ve çerez sorunları yoktur). Güvenlik başlıkları (CSP, X-Frame-Options vb.) nginx tarafından eklenir.
- Tarih/saatler her zaman fabrika saat diliminde gösterilir (tarayıcının saat diliminden bağımsız).

---

## 12. Simülatör (`apps/simulator`)

- Her simüle makine için ayrı portta gerçek S7 protokolü konuşan bir sunucu (python-snap7) açar; böylece Node-RED akışları simülatör ve gerçek PLC için **aynıdır**. Makineler `apps/simulator/machines.yaml` içinde tanımlanır.
- Kontrol API'si (geliştirme/test): `GET /machines`, `POST /machines/{code}/stop?seconds=`, `/resume`, `/reset-counters`, `/disconnect?seconds=`.
- Konfigüre edilebilir senaryolar: normal üretim, rastgele duruşlar, mikro duruşlar, hurda oranı, **sayaç sıfırlanması**, bağlantı kopması, yavaş çalışma (Performance kaybı).
- Simüle makinelerin DB düzeni seed verisindeki `tags_json` ile birebir eşleşir.

---

## 13. Operasyon

Ayrıntılı kurulum ve işletim talimatları: **README.md**.

- Compose proje adı `v-mes-2`'dir. Aynı makinedeki eski `../v-mes` projesiyle konteyner ve port çakışmasını önlemek için bu ad değiştirilmemelidir; yerel `.env` dosyasında farklı host portları kullanılır.
- Günlük komutlar `Makefile` içindedir; Node.js/Python yerelde kurulu olmasa da tüm derleme ve testler Docker içinde çalışır.
- **Ortamlar:** `docker-compose.yml` (geliştirme; `dev` profili simülatörü başlatır) + `docker-compose.prod.yml` katmanı (üretim):
  - Web yalnızca HTTPS (nginx TLS 1.2/1.3, HTTP/2, HSTS; 80 → 443). Refresh çerezi `Secure`.
  - MSSQL, Node-RED editörü ve EMQX paneli yalnızca `127.0.0.1`; API/ingestion portları kapalı (web üzerinden erişilir).
  - Saha edge'leri broker'a MQTT TLS (8883) ile bağlanır: `FLOW_MQTT_TLS=true` olduğunda akış üretici her sekmeye `tls-config` düğümü ekler (CA yolu `${MQTT_CA_FILE}` ortam değişkeninden).
  - Sertifikalar `infra/certs/` altında (git dışı); test için `scripts/gen-certs.sh`.
- **Güvenlik başlıkları** (CSP, X-Frame-Options, nosniff, Referrer-Policy) nginx'te; giriş uç noktasında IP başına dakikada 10 istek sınırı (API'deki kullanıcı adı bazlı kilide ek).
- **Zamanlanmış bakım işleri** API süreci içinde çalışır; `sp_getapplock` ile çok örnekli dağıtımda tek örnekte yürür, durumu `dbo.job_runs`'ta tutulur (`/api/admin/jobs`): saatlik partition garantisi; gece (`maintenance_hour_local`, varsayılan 02:00) saklama süresi temizliği, columnstore sıkıştırma, oturum temizliği.
- **Yedekleme:** `scripts/backup.sh` (CHECKSUM + RESTORE VERIFYONLY ile doğrulanır, `BACKUP_KEEP_DAYS` saklama); `scripts/restore.sh … --yes` yazan servisleri durdurup geri yükler ve uygulama kullanıcısını yeniden eşler. Yedekler `./backups` klasörüne (MSSQL konteynerinde `/var/opt/mssql/backup`) yazılır.
- Her servis sağlık uç noktası sunar; compose healthcheck'leri bunlara bağlıdır. Tüm servislerde log döndürme (json-file, 5 × 10 MB).
- Ingestion ve API veritabanı/broker bağlantısı koptuğunda kendiliğinden yeniden bağlanır; ingestion veri yazılamazken tamponlar (üst sınırlı) ve kalıcı MQTT oturumu sayesinde kısa kesintilerde QoS 1 mesajlar broker'da bekler.
- Şema değişiklikleri yalnızca yeni bir `db/migrations/V###__ad.sql` dosyasıyla yapılır. Uygulanmış bir dosya değiştirilirse migration aracı durur. `DB_RESET` yalnızca adı `_TEST` ile biten veritabanlarında çalışır.

---

## 14. Geliştirme Aşamaları

| # | Aşama | Çıktı |
|---|---|---|
| 1 | Temel altyapı | Monorepo, docker-compose, DB migration'ları, `contracts` paketi |
| 2 | Veri hattı | Simülatör → Node-RED → EMQX → ingestion → MSSQL; sayaç farkları, durum makinesi, Socket.io |
| 3 | Konfigürasyon | FastAPI auth + roller, ana veri CRUD, PLC doğrulama, akış önizleme/deploy uç noktaları |
| 4 | OEE motoru | Vardiya, ürün, iş emri, duruş, hurda; OEE ve rapor endpoint'leri + birim testleri |
| 5 | Ön yüz | Canlı panel, makine detayı, operatör ekranı, konfigüratör, raporlar |
| 6 | Sağlamlaştırma | TLS, retention/partition job'ları, uçtan uca testler, dokümantasyon |
| 7 | Saha doğrulaması | Fiziksel S7-1200/1500 test PLC'si ile bağlantı, PLC bağlantı testi uç noktası, gerçek adreslerle akış doğrulaması |
| 8 | Fabrika seviyesi ve vardiya planlaması — **uygulandı (2026-11-18, V006)** | `sites`, `areas.site_id`; tekil makine = `is_standalone` tek makineli hat; vardiyalar fabrika bazında ve sürümlü (`shift_versions`); çalışma düzenleri; hat planı (`line_plans`, planlama birimi hat; varsayılan düzen = süresiz kayıt); `machine_shifts` kaldırıldı. Ekranlar: konfigüratörde fabrika seviyesi ve tekil makine, Tanımlar → Vardiyalar'da sürümler ve çalışma düzenleri, yeni **Vardiya planı** ekranı, raporlarda fabrika kapsamı (tek fabrikada gizli), canlı panelde fabrika başına vardiya. Fabrika bazında yetki ve saat dilimi gerekmedi (her fabrika ayrı sunucu, Buzdolabı 1 + 2 aynı sunucuda ortak yetkiyle; hepsi Türkiye'de). UNS topic'i değişmedi. Sahaya boş veritabanıyla kurulur: Buzdolabı 2 hiyerarşisi `b2-` slug'larıyla yeniden tanımlanır, Mekanik'in akışı yeniden dağıtılır. **Sonraya bırakılanlar:** istisnalar (bayram/tatil "üretim yok", fazla mesai "ek vardiya") planın üstüne ayrı bir katman olarak eklenir. **Ayrı iş (montaj bandı devreye girmeden önce):** seri hatta hat OEE'si hattın çıkışına (son istasyon sayacı, darboğaz çevrimi) göre hesaplanmalı; şu an makine toplamı alınıyor. |
| 9 | Karma edge: HUBBOX + doğrudan PLC erişimi — **uygulanıyor (2026-11-26, V008)** | Bkz. §14.1. `edges.kind` (`hubbox` / `local`); sunucudaki Node-RED, PLC'leri doğrudan okuyan "yerel edge" olur; MQTT modu, TLS ve Node-RED kimlik bilgileri global ayar yerine edge türünden gelir. |
| 10 | PLC arıza kodundan otomatik duruş nedeni — **taslak (2026-11-27)** | Bkz. §14.2. Yeni tag rolü `fault_code`; makineye özel kod → duruş nedeni listesi (`machine_fault_codes`, TIA'dan içe aktarılır); ingestion duruş kaydını açarken kodu yazar ve eşlenmişse nedeni atar (`reason_source = plc`); operatör değiştirebilir. |
| 11 | UNS topic'i: fabrika / alan / makine — **uygulandı (2026-12-16)** | Bkz. §4. `factory/{alan}/{hat}/{makine}` yerine `{fabrika}/{alan}/{makine}`; hat topic'ten çıktı, heartbeat fabrika başına. Veritabanı değişmedi. Buzdolabı 1 + 2 tek fabrika (`buzdolabi`) altında bölüm bazında (`mekanik-1`, `mekanik-2`) tanımlanır; prod'a boş veritabanıyla geçilir. |
| 12 | Tanım dosyası — **uygulandı (2026-12-17)** | Bkz. §7.3. Kurulum tanımlarının JSON dışa aktarımı, boş kuruluma doğrulamalı içe aktarma, sıfırlamada otomatik dışa aktarma, makine dosyası. Veritabanı değişmedi. |
| 13 | Enerji izleme — **adım 1–3 ve maliyet uygulandı (2026-12-25, V011–V013), Energy Suite düzeni (2026-12-28, V014)** | Bkz. §14.3. PLC'nin okuduğu enerji analizörleri `DB_Energy` üzerinden toplanır; **Enerji** ekranında tanımlanır, izlenir ve raporlanır. |

### 14.1. Aşama 9 taslağı — Karma edge (HUBBOX + doğrudan PLC erişimi)

> **Durum (2026-11-26):** Edge türleri, türe göre MQTT/kimlik ayarları, arayüz ve dokümanlar uygulandı (V008); PLC bağlantı testi uygulandı (§7.1); §1, §7.1 ve §8 güncellendi. **Kalan:** sahada pilot (PUT/GET kapalı teşhisi gerçek PLC'de doğrulanmalı; simülatör bunu taklit etmiyor).

**Karar (2026-11-25):** Yeni makine ve hatlarda PLC'lere fabrika ağından doğrudan erişilebiliyor; eski makineler ise HUBBOX arkasında kalıyor. Bu yüzden iki yol **aynı kurulumda birlikte** kullanılır. Hangi yolun kullanılacağı makine bazında seçilir, çünkü atama zaten `machine_plc_configs.edge_id` ile yapılıyor.

```
 Eski makine:  PLC ──► HUBBOX (Node-RED, inline MQTT) ──MQTT/TLS 8883──┐
                                                                     ├──► EMQX ──► Ingestion
 Yeni makine:  PLC ──TCP 102──► Sunucu (nodered konteyneri) ──1883 (iç)─┘
```

Değerlendirilen diğer seçenekler:
- **Yalnızca sunucu Node-RED'i:** Eski makineler için uygun değil. Bu makinelerin PLC'leri izole ağda ve çoğunun IP'si aynı (`192.168.10.1`).
- **Alan başına ayrı edge VM/IPC (OT DMZ):** Şimdilik gerek yok. Makine sayısı veya IT'nin segmentasyon talebi bunu gerektirirse eklenir. Bu edge'ler, MQTT/TLS ile bağlandıkları için davranış olarak HUBBOX'a benzer.
- **Ingestion içinde yerleşik S7 sürücüsü:** Node-RED zinciri (akış üretimi, deploy, status, simülatör) çalışıyor ve test edilmiş; değiştirilmez.

#### Edge türleri

| | `hubbox` (mevcut) | `local` (yeni) |
|---|---|---|
| Node-RED | HUBBOX içindeki konteyner, ör. `https://10.146.168.19:1880` | Sunucudaki compose `nodered` servisi, `http://nodered:1880` (sabit) |
| Admin API kimliği | `EDGE_NODERED_USER/PASSWORD`, `EDGE_NODERED_TLS_VERIFY` | `NODERED_ADMIN_USER/PASSWORD` (compose zaten tanımlıyor; API'ye de verilir) |
| Akıştaki MQTT | `inline`: host, kullanıcı ve CA yolu akışa yazılır (`FLOW_MQTT_*`) | `env`: `${MQTT_HOST}` vb., Docker iç ağında `emqx:1883`, TLS yok |
| PLC erişimi | HUBBOX'un makine ağı | Sunucudan PLC'ye yönlendirilmiş fabrika ağı (TCP 102) |
| Saat | HUBBOX'ta `ntp-sync` yığını gerekli (§6.1 kurulum) | Sunucu saati (kurumsal NTP); ek iş yok |
| Uyumluluk kontrolü | Mevcut kontroller | Aynı kontroller; ek olarak PLC erişimi (bkz. bağlantı testi) |

- Bir kurulumda en fazla **bir** `local` edge olur (filtreli benzersiz indeks). Kodu kurulumda sabittir, ör. `sunucu`. Heartbeat ve makine bazında `status` aynen çalışır.
- `FLOW_MQTT_MODE` artık global olarak kullanılmaz; mod edge türünden gelir. `FLOW_MQTT_HOST/USER/PASSWORD/TLS/CA_FILE` yalnızca `hubbox` edge'lerine uygulanır. Eski `.env` dosyalarında kalan `FLOW_MQTT_MODE` yok sayılır ve bir uyarı loglanır.
- Edge kimlik bilgileri veritabanına yazılmaz; türe göre `.env` dosyasından seçilir.

#### Veri modeli (V008, taslak)
- `edges.kind varchar(16) NOT NULL DEFAULT 'hubbox'` ve `CHECK (kind IN ('hubbox','local'))`.
- `WHERE kind = 'local'` filtreli benzersiz indeks.
- Mevcut kayıtlar `hubbox` olarak kalır; veri taşıma gerekmez.

#### Akış üretimi ve deploy
- Akış üreteci `MqttOptions`'ı edge başına kurar: `local` için `mode=env, tls=false`, `hubbox` için bugünkü `FLOW_MQTT_*` ayarları. Sekme ve düğüm yapısı iki türde aynıdır.
- **Makineyi edge'ler arasında taşımak:** Konfigüratörde makinenin edge'i değiştirilir, ardından iki edge de deploy edilir. Eski edge'de hattın başka makinesi kalmadıysa o hattın sekmesi silinir; kaldıysa sekme yeniden üretilir. Yeni edge'de sekme eklenir. Aynı hattaki makineler farklı edge'lerde olabilir, çünkü her edge'de hat sekmesi yalnızca o edge'in makinelerini içerir. Taşıma sırasında PLC kısa süre iki edge'den okunabilir veya hiç okunmayabilir: önce yeni edge, sonra eski edge deploy edilir; sayaç farkı ve boşluk (`*_gap`) mantığı bu durumu karşılar. Bu senaryo test edilmelidir.
- **PLC bağlantı testi** (`POST /api/plc/test`, ayrıntı §7.1) bu aşamada eklendi. Doğrudan erişimde kurulumun ilk adımı budur: edge türünden bağımsız olarak Node-RED üzerinden tek seferlik okuma yapılır, ulaşılamama, PUT/GET kapalı veya adres hatası ayrı ayrı raporlanır.

#### Arayüz
- **Edge formu:** Tür seçimi eklenir. `local` seçilince URL sabittir ve gizlenir; zaten bir `local` edge varsa bu seçenek devre dışı kalır.
- **Konfigüratörde makinenin edge seçimi:** Listede tür etiketi gösterilir ("Sunucu (doğrudan)" / "HUBBOX").
- **Edge Kontrol ekranı:** MQTT satırı türe göre gösterilir (iç 1883 veya 8883 TLS + CA).

#### Ağ ve PLC gereksinimleri (doğrudan erişim)
- PLC'nin fabrika ağında **benzersiz ve sunucudan yönlendirilebilir** bir IP'si olmalıdır. Aynı IP ile teslim edilmiş makineler HUBBOX ile kalır. Alternatifi, makine başına 1:1 NAT yapan bir router'dır; o seçenek bu aşamanın kapsamı dışındadır.
- IT kuralı: sunucu (ör. `10.3.65.98`) → PLC ağı, **yalnızca TCP 102**, bağlantıyı yalnızca sunucu başlatır. PLC'den sunucuya hiçbir kural gerekmez.
- §7.2 aynen geçerlidir: PUT/GET açık, okunan DB'lerde "optimized block access" kapalı. PLC'ye yazılmaz.
- PLC'nin eşzamanlı bağlantı kapasitesi HMI, SCADA ve TIA bağlantılarıyla paylaşılır; edge makine başına tek bağlantı açar.
- **Yük:** Tek Node-RED süreci birçok PLC'yi okur. `poll_ms` 1000 ile onlarca makine beklenen yüktür; sunucuda Node-RED'in CPU ve bellek kullanımı izlenir. Belirgin bir sınır görülürse ikinci bir edge (alan başına edge VM) eklenir.

#### Hata davranışı
- Sunucu ile PLC arasındaki ağ koparsa yalnızca ilgili makine `offline` olur. Yerel edge'in heartbeat'i sürer, böylece edge düşmesi ile PLC kopması ayrı ayrı görünür (§8). Kesinti sırasında sayılan adetler bağlantı gelince `*_gap` olarak yazılır (§9).
- Edge ile broker aynı sunucuda olduğu için tampon (store-and-forward) gerekmez.
- Sunucu düşerse tüm sistem zaten durur; yerel edge ek bir tek-nokta-arıza oluşturmaz.

#### Uygulama sırasında güncellenecek dokümanlar
- §1 diyagramı, §7.1 madde 3–4 (edge türleri, MQTT modu), §8 ilk madde (PLC'lere iki erişim yolu).
- `docs/KURULUM-UBUNTU.md`: `FLOW_MQTT_*` ayarları yalnızca HUBBOX için; yerel edge kaydı; IT kural talebi metni.
- `docs/YENI-MAKINE-EKLEME.md`: Başa "HUBBOX mı, doğrudan mı?" karar adımı eklenir (benzersiz IP, TCP 102 kuralı, bağlantı testi).

#### Pilot
Yeni hatlardan, PLC'si fabrika ağında olan tek bir makine seçilir. Sırasıyla: IT kuralı, bağlantı testi, `local` edge'e atama, deploy ve bir vardiya boyunca HUBBOX'lı bir makineyle karşılaştırmalı gözlem.

#### Sonraya bırakılanlar
- Alan başına ayrı edge VM/IPC (OT DMZ, MQTT köprüsü ve tampon ile).
- OPC UA sürücüsü: S7-1500'ün dahili sunucusu. Optimize DB'leri ve sembolik erişimi açar; PLC'de runtime lisansı gerekebilir.
- Eski makinelerin NAT router ile doğrudan erişime alınması.

#### Açık sorular
- IT, sunucu VLAN'ından yeni hatların PLC ağına TCP 102 izni verecek mi? Yoksa OT tarafında ayrı bir edge mi isteyecek?
- Kurulum başına doğrudan erişilecek PLC sayısı nedir (yük tahmini)?
- Bu PLC'leri okuyan başka sistemler (SCADA vb.) var mı?

### 14.2. Aşama 10 taslağı — PLC arıza kodundan otomatik duruş nedeni

> **Durum (2026-11-27):** Adım 2 uygulandı (V009, `fault_code` rolü, ingestion kod seçimi ve SQL eşleme; operatör atamasında `reason_source = 'operator'`). §5 ve §6 güncellendi. İlk gerçek makinenin alarmları bit tabanlı çıktı (WinCC *Discrete alarms*); bu yüzden **alarm bitleri** öne alındı (aşağıda "Alarm bitleri"). Adım 3 (alarm bitleri, V010), adım 4 (API + konfigüratörde kod listesi) ve adım 5 (operatör ekranı, makine detayı, raporlar, e2e) uygulandı. Kalan: "Sonraya bırakılanlar".

**Amaç:** Bazı makinelerde PLC, duruşun nedenini bir arıza kodu olarak veriyor. Bu kod ile duruş nedeni operatörün elle girmesi yerine otomatik atanır. Operatör yalnızca eşlenmemiş kodlarda ve PLC'nin yanlış söylediği durumlarda müdahale eder.

**Kararlar (2026-11-27):**
- **Sinyal biçimi:** İki biçim desteklenir, ikisi de aynı kod listesine ve aynı seçim kuralına iner:
  - **Sayısal arıza kodu** (tek tag; 0 = arıza yok). Adım 2'de uygulandı.
  - **Alarm bitleri** (2026-11-27): HMI alarm listesindeki her alarm PLC'de bir bittir. V-MES alarm dizilerini doğrudan okur; PLC'de değişiklik gerekmez. Kod = HMI alarm ID'si.
- **Eşleme kapsamı:** **Makineye özel** kod listesi. Aynı PLC programını kullanan makineler için "başka makineden kopyala" yeterli; ortak liste şablonu gerekirse sonra eklenir.
- **Açıklamalar:** Kod açıklamaları TIA'dan içe aktarılır (bkz. Konfigüratör).
- **Operatör düzeltmesi:** PLC'nin atadığı nedeni operatör **değiştirebilir**. Ham kod kayıtta kalır, böylece PLC ile operatörün ayrıştığı durumlar ölçülebilir.

#### Alarm bitleri (2026-11-27)
İlk saha makinesinin alarm listesi (WinCC *HMI alarms → Discrete alarms* dışa aktarımı, xlsx) incelendi:
- Sütunlar: `ID`, `Alarm text [<dil>]`, `Class`, `Trigger tag`, `Trigger bit`, onay/rapor/info sütunları (kullanılmaz).
- 1536 satır; ID'ler benzersiz; yalnızca 763'ünün gerçek metni var (gerisi `ST05[025]:` gibi boş yer tutucu).
- Tetik tag'leri word dizileri (`General` 512 bit, `Alarms_ST01..05` 64'er, `Net_Alarms` 256) ve tek word'ler (`HMI_ALARM_ALARM_WORD1..28`). Toplam ~96 word.
- Bazı metinlerde canlı değer alanı var (`[<field ref="0" />]`); içe aktarmada atılır.
- Listede duruşa yol açmayan uyarılar da var (ör. gres seviyesi düşük, "Automatic not possible!").

**Bit numarası → PLC adresi.** WinCC'de `Trigger bit` = n, tetik tag'inin başladığı bayt `A` ise: word `i = n div 16`, word içi bit `k = n mod 16`; bayt `A + 2i + (k < 8 ? 1 : 0)`, bit `k mod 8` (Siemens word'ünde yüksek bayt önce). Örnek: `ALM[001]` bit 8 → `DBX(A+0).0`. Kod listesinde her alarmın **mutlak bit adresi** (`DB10,X0.0` biçiminde) tutulur. Böylece V-MES'teki alarm tag'lerinin nasıl gruplandığı (tek büyük dizi veya ayrı word'ler) eşlemeyi etkilemez.

**Tetik tag'lerinin adresi** alarm listesinde yoktur. HMI tag tablosundan (adresli erişimde `%DB10.DBW0`) veya sembolik erişimde PLC tag yolu + DB'nin yazdırılmış PDF'inden (mevcut PDF okuyucu) bulunur. İçe aktarma ikisini birlikte alır: alarm listesi + tag tablosu/DB PDF'i.

**Tag rolü `alarm_bits`:** WORD dizisi (`DB10,WORD0.32` → 32 word) veya tek WORD; makinede birden çok olabilir; toplam en fazla 256 word. Adres sözdizimi dizi uzunluğuyla genişler (`node-red-contrib-s7`'nin `.n` dizi gösterimi). Yalnızca bu rol dizi alabilir.

**Edge:** Üretilen normalize fonksiyonu alarm tag'lerini `tags` içine koymaz (her okumada ~96 değerin `machine_telemetry`'ye yazılmasını önlemek için). Bunun yerine word'leri çözer ve **aktif bitlerin mutlak adreslerini** yeni isteğe bağlı `alarms` alanında gönderir: `"alarms": {"10": [0, 137]}` (DB → `bayt*8 + bit` listesi; çoğu zaman boş). Alan eklemelidir; eski ingestion onu yok sayar. Kod listesi edge'e gitmez, liste değişince akışın yeniden yüklenmesi gerekmez.

**Ingestion:** Makine kayıt tablosuyla birlikte kod listesi de yüklenir (bit adresi → kod, duruşa sayılmayan kodlar). `FaultTracker` makine başına **birden çok eşzamanlı aktif kodu** izler. Seçim kuralı aynıdır (pencerede ilk başlayan kod; yoksa duruş anında süren kod). Aynı okumada birden çok kod başlarsa en küçük ID seçilir. Duruşa sayılmayan kodlar (`counts_as_stop = 0`) hiç izlenmez. Listede olmayan bir bit aktifse kod üretmez ve bir kez uyarı loglanır. Sayısal arıza kodu da aynı yoldan geçer (tek elemanlı küme).

**Kod listesi alanları (içe aktarma şablonu):**

| Alan | Zorunlu | Not |
|---|---|---|
| Kod (`ID`) | evet | Alarm ID'si veya sayısal arıza kodu |
| Metin (`Alarm text`) | evet | Boş veya yalnızca `XXX[nnn]:` olan satırlar atlanır; birden çok dil sütunu varsa önce `tr-TR` |
| Tetik tag'i + bit (`Trigger tag`, `Trigger bit`) | alarm bitlerinde evet | Tag tablosuyla mutlak adrese çevrilir |
| Grup (`Class`) | hayır | Süzme ve raporlama (ör. istasyon) |
| Duruş nedeni | hayır | V-MES neden adı veya kodu; bilinmeyen ad uyarı verir, satır yine alınır |
| Duruşa sayılır | hayır | evet/hayır, varsayılan evet |

WinCC dışa aktarımı olduğu gibi yüklenebilir; aynı sütunlar Excel'de düzenlenip yeniden yüklenebilir. Kod listesi ekrandan da aynı sütunlarla Excel olarak indirilebilir. İlk yüklemede metni dolu tüm satırlar eşlenmemiş olarak alınır. Yeniden yüklemede mevcut kodun nedeni yalnızca dosyada neden doluysa değişir.

**V010:** `machine_fault_codes` tablosuna `bit_address varchar(24) NULL` (makine içinde benzersiz, filtreli indeks), `plc_group nvarchar(64) NULL`, `counts_as_stop bit NOT NULL DEFAULT 1`; `plc_text` 200 → 400.

#### Veri modeli (V009, taslak)
- **Yeni tag rolü `fault_code`:** BYTE, INT, WORD veya DINT; makinede en fazla bir tane; isteğe bağlı. Çalışma durumunu etkilemez: durum yine `running` / `state_code` / sayaçtan gelir (§6 madde 4), arıza kodu yalnızca nedeni belirler. Kurallar `packages/contracts/src/plc.ts` ve test vektörlerine eklenir.
- **`machine_fault_codes`:** `machine_id`, `code` (int), `plc_text` (nvarchar, TIA'daki açıklama), `reason_id` (NULL = kod biliniyor ama henüz bir nedene bağlanmadı), `updated_at`, `updated_by`. Birincil anahtar `(machine_id, code)`. `code = 0` kaydedilemez.
- **`downtime_logs` ek sütunları:**
  - `plc_fault_code int NULL`: duruş için seçilen ham kod. Operatör nedeni değiştirse de korunur.
  - `reason_source varchar(16) NULL`, `CHECK IN ('plc','operator')`. Nedeni boş kayıtta NULL. Mevcut kayıtlarda nedeni dolu olanlar `operator` yapılır.
- `state_code` rolü değişmez. **Açık konu:** makinede `fault_code` yoksa `state_code`'un 0 ve 1 dışındaki değerleri arıza kodu sayılabilir; bu ek ancak böyle bir makine çıkarsa yapılır.

#### Ingestion: kod seçimi ve atama
- Makine başına arıza kodu değişimleri (zaman, değer) son birkaç dakika için bellekte tutulur. Değer zaten telemetriyle `machine_telemetry`'ye yazıldığı için ayrıca saklanmaz.
- Duruş kaydı, duruş başladıktan `min_downtime_seconds` sonra açılır (§6 madde 4). O ana kadar kod okunmuş olur; kayıt **nedeniyle birlikte** açılır, sonradan güncelleme gerekmez.
- **Kod seçimi (ilk sinyal ilkesi):**
  1. Duruştan en fazla 5 sn önce ile 30 sn sonra arasında **başlayan** ilk sıfır dışı kod alınır.
  2. Yoksa daha önce başlamış ve duruş anında (5 sn toleransla) hâlâ aktif olan kod alınır (ör. makine arızadan sonra çevrimi bitirip durdu).
  3. Yoksa kod yoktur.
  Makine çalışırken de süren bir kod (uyarı veya durum kodu) pencere içinde başlayan yeni bir koda üstün gelmez (dev ortamında simülatörün `state_code`'u ile görüldü: çalışırken 1 olduğu için duruşa 1 atanıyordu).
  Duruş sırasında kodun değişmesi nedeni değiştirmez: ilk arıza çoğu zaman ikincil alarmları tetikler. Duruş kod değişiminde bölünmez. Süreler (`FAULT_PRE_SECONDS=5`, `FAULT_POST_SECONDS=30`) ayardır; `FAULT_POST_SECONDS` `min_downtime_seconds`'tan büyük olamaz, yoksa kayıt açıldığında pencere henüz kapanmamış olur.
- **Eşleme SQL'de yapılır:** Ingestion yalnızca kodu yazar. `INSERT` aynı ifadede `machine_fault_codes`'tan `reason_id`'yi okur ve bulursa `reason_source = 'plc'` yazar. Eşleme tablosu değişince ingestion'ın yeniden yüklenmesi gerekmez.
- Kod yoksa veya eşlenmemişse neden boş kalır ve operatöre sorulur (bugünkü davranış). Ham kod yine yazılır.
- Mikro duruşlar kayıt açmadığı için neden almaz (değişiklik yok).
- `downtime_opened` canlı olayına `reason_id` ve `plc_fault_code` eklenir.

#### Konfigüratör
- Tag tablosunda yeni rol: **Arıza kodu**.
- Makine için yeni bölüm **Arıza kodları:** Kod / PLC açıklaması / Duruş nedeni (seçim) tablosu; satır ekleme/silme; **Başka makineden kopyala**.
- **TIA'dan içe aktarma:** Tag içe aktarmanın kaynakları (yapıştırma, xlsx/csv, yazdırılmış PDF) kullanılır. Kod ve açıklama sütunları içerikten tanınır (tamsayı sütunu + metin sütunu). Aralık satırları (ör. 10–14 aynı metin) koda açılır; en fazla 1000 kod. İçe aktarma yalnızca kod ve açıklamayı doldurur; nedenler elle seçilir. Mevcut kodların nedeni korunur, açıklaması güncellenir.
- **Geriye dönük uygulama:** Kayıtta, yeni eşlenen kodlar için "bu kodu taşıyan, nedeni atanmamış son N gündeki duruşlara da uygula" seçeneği. Yalnızca nedeni boş kayıtlara dokunur; `reason_source = 'plc'` yazar.
- Duruş nedenleri kataloğu (`downtime_reasons`) global kalır; birden çok PLC kodu aynı nedene bağlanabilir (ör. 12 ve 13 → "Pnömatik arıza").

#### API
```
GET  /api/machines/{id}/fault-codes            (liste + son 30 gün duruş/nedeni boş sayıları + listede olmayan kodlar)
PUT  /api/machines/{id}/fault-codes            (tüm liste, en fazla 5000 kod; engineer+)
POST /api/machines/{id}/fault-codes/import     (dosya/metin → mevcut listeyle birleşmiş önizleme; kaydetmez)
GET  /api/machines/{id}/fault-codes.xlsx       (Excel; aynı sütunlarla geri yüklenebilir)
POST /api/machines/{id}/fault-codes/apply      (geriye dönük uygulama: {days: 1–90}; etkilenen kayıt sayısı döner)
```
- İçe aktarma makineye bağlıdır: tetik tag'i, makinenin aynı adlı (tag adı biçiminde) `alarm_bits` tag'inin adresiyle mutlak bit adresine çevrilir. "Başka makineden kopyala" istemcide yapılır (kaynak listeyi okuyup PUT).
- Neden atama uç noktası (`PATCH /api/downtimes/{id}`, operatör+) `reason_source = 'operator'` yazar; neden kaldırılırsa NULL.
- Operatör ekranı yanıtına son 8 saatteki PLC atamalı duruşlar eklenir (`plc_downtimes`; düzeltme için). Duruş kayıtları `reason_source`, `plc_fault_code` ve kod listesindeki metni (`plc_fault_text`) taşır.
- `GET /api/machines/{id}/fault-codes/unmapped?days=30`: duruşlara yazılmış, listede olmayan veya bir (aktif) nedene bağlı olmayan kodlar (uyarılar hariç), toplam süreye göre.

#### Ekranlar
- **Operatör ekranı:** "PLC'nin atadığı nedenler" kartı (son 8 saat): **PLC** rozeti, neden, "PLC kodu 1 — ALM[001]: …"; dokununca neden değiştirilir. Nedeni girilmemiş duruşlarda ve neden seçme penceresinde kod ve metni gösterilir.
- **Makine detayı:** Son duruşlarda PLC rozeti ve kod/metin. Makinede `fault_code` veya `alarm_bits` tag'i varsa "Eşlenmemiş PLC kodları" kartı: kod, metin, duruş sayısı, toplam süre, nedeni boş kalan, son görülme; konfigüratördeki listeye bağlantı. Alarm tag'leri canlı değerlerde gösterilmez.
- **Raporlar:** Pareto değişmez (nedeni dolu duruşlar zaten girer). Pareto ayrıntı listesinde PLC rozeti ve kod. *Sonraya:* PLC atamalı duruşlardan operatörün değiştirdiği oran (eşleme kalitesi).

#### Simülatör ve testler
- Simülatöre arıza kodu senaryosu: rastgele duruşlarda kod yazılır (bazıları duruştan birkaç saniye sonra, bazıları eşlenmemiş).
- Testler: contracts kuralları; ingestion kod seçimi (duruş anında aktif kod, sonradan gelen kod, kod yok, ikincil alarm, mikro duruş); SQL eşleme; API entegrasyon (liste, kopyalama, içe aktarma, geriye dönük uygulama, operatör düzeltmesi); e2e.

#### PLC gereksinimi
- Arıza kodu, **arıza resetlenene kadar** PLC'de kalmalıdır (en az birkaç `poll_ms`). Edge PLC'yi `poll_ms` aralığıyla okuduğu için bundan kısa süren bir kod kaçırılabilir. Kod anlık görünüp sıfırlanıyorsa PLC programında reset gelene kadar tutulmalıdır.
- Kod tag'i diğer tag'ler gibi optimize edilmemiş bir DB'de olmalıdır (§7.2).

#### Uygulama sırası
1. Bu taslak.
2. V009, contracts ve ingestion: kodlar kaydedilir, eşlenenler otomatik atanır. **(uygulandı)**
3. **(uygulandı)** Alarm bitleri: V010, `alarm_bits` rolü ve dizi adresi (contracts), edge'de `alarms` alanı (akış üretici), ingestion'da çok kodlu izleme; simülatörde alarm dizisi.
4. **(uygulandı)** API ve konfigüratör: kod listesi (Excel indir/yükle), WinCC alarm listesi içe aktarma (tetik tag'i makinenin aynı adlı alarm tag'iyle çözülür), kopyalama, geriye dönük uygulama. HMI tag tablosundan alarm tag'lerini otomatik oluşturma sonraya kaldı.
5. **(uygulandı)** Operatör ekranı, makine detayı, rapor ayrıntısı, e2e (simülatör alarmından operatör düzeltmesine uçtan uca), dokümanlar.

#### Sonraya bırakılanlar
- Alarm geçmişi (her alarmın açılış/kapanış kaydı) ve alarm Pareto'su; şimdilik yalnızca duruşa atanan kod saklanır.
- Makineler arası ortak kod listesi şablonu.
- Eşleme kalitesi göstergesi (PLC'nin atadığı nedenlerden operatörün değiştirdiği oran).
- HMI tag tablosundan alarm tag'lerini otomatik oluşturma.
- Duruşu kod değişiminde alt duruşlara bölmek.

#### Açık sorular
- ~~TIA'daki açıklamaların kaynağı~~ → WinCC *Discrete alarms* xlsx dışa aktarımı (2026-11-27).
- Tetik tag'lerinin adresleri: HMI tag tablosu dışa aktarımı mı, DB PDF'i mi? (kullanıcı hazırlıyor)
- Pilot makinelerde kod PLC'de reset gelene kadar kalıyor mu?

### 14.3. Aşama 13 — Enerji izleme

**Karar (2026-12-25):** V-MES analizöre Modbus ile bağlanmaz. PLC (çoğunlukla S7-1500, genelde PLC başına 1 analizör) analizörü okur ve `DB_Energy`'ye yazar; V-MES bu DB'yi mevcut S7 yoluyla okur. Kaynak: `docs/plc/EnergyMeter.scl`.

- **Analizör ayrı bir varlıktır** (`energy_meters`), makine tag'i değildir: fabrikaya bağlıdır, makine ilişkisi isteğe bağlıdır. `parent_id` üst sayacı gösterir (toplamlarda çift sayımı önlemek için). Kaynak: edge + PLC adresi + DB numarası + başlangıç ofseti + `DB_Energy.Meter[n]` sırası.
- **DB düzeni** analizör başına 160 bayttır; alan listesi `contracts/src/energy.ts`, `mes_api/energy.py` ve SCL dosyasında aynıdır (ortak vektör: `test-vectors/energy.json`). Enerji sayaçları UDInt, birim 0,01 kWh / 0,01 kvarh (S7 okuyucu 64 bit desteklemez).
- **Energy Suite düzeni (V014):** PLC'de analizör zaten `EnS_typeEnergyAdv` yapısına okunuyorsa PLC'ye dokunulmaz: `layout = 'energy_suite'`, DB numarası ve yapının başlangıç ofseti (`db_offset`) analizörde tanımlanır (ofset `vmes` düzeninde de kullanılabilir). Edge, değerleri `DB_Energy` alanlarına çevirir; ingestion aynı kalır. Enerji ve güç birimi zorunlu seçilir. `comm_ok`, `status` değerinden (`status_ok`; boşsa değerlendirilmez), `update_count` ölçümlerin son değişme zamanından üretilir; gerilim ve frekansın hepsi 0 ise ölçüm geçersizdir; bu sırada `status` 0 veya 16#FFFF (başlangıç değeri) ise durum `off` (enerji yok / makine kapalı), değilse `comm_error` olur. Yapı tek bir toplam reaktif enerji verir: `e_reactive_q1`'e yazılır, endüktif / kapasitif ayrımı ve THD yoktur. Tüketim sayacı yapının dışındaysa `energy_address` ile gösterilir.
- **Örnek ne zaman işlenir:** `comm_ok` ve `enabled` 1 iken ve `update_count` değişmişse. Haberleşme hatasında DB'de kalan eski değerler ve PLC yeniden başlayınca oluşan sıfırlar ölçüm sayılmaz.
- **Sayaç artışı:** taşma ve sıfırlanma tanınır; analizörün `max_power_kw` değeriyle açıklanamayan sıçrama sayılmaz. `COUNTER_GAP_SECONDS`'tan (300 sn) uzun kesintiden sonraki artış `is_gap = 1` ile ayrı yazılır: toplama girer, tek bir saate yığılmış tüketim gibi gösterilmez.

| Tablo | İçerik |
|---|---|
| `energy_deltas_15m` | 15 dakikalık tüketim ve üretim artışları (süresiz); saatlik, günlük, aylık raporların kaynağı |
| `energy_samples_1m` | Dakikalık ortalama ölçümler ve en yüksek toplam aktif güç; `energy_minute_retention_days` (365) sonra silinir |
| `energy_meter_status` | Son durum ve son değerler |
| `energy_counter_state` | Fark hesabının kaldığı yer |

API: `/api/energy/meters` (CRUD, durum, son değerler), `/meters/{id}/history` (eğriler, tüketim), `/consumption` (dönem tüketimi), `/report` (tüketim, demand, reaktif oran, ısı haritası, CSV). Ekranlar 5 sn'de bir API'yi sorgular. Güç faktörü (P/S) ve demand (15 dk enerji × 4) saklanmaz, hesaplanır.

**Rapor kuralları (V012):** Fabrika toplamı üst sayacı olmayan aktif analizörlerden hesaplanır. Demand, 15 dakikalık enerjinin 4 katıdır; kesinti sonrası artış (`is_gap`) tüketime girer, demand'e ve ısı haritasına girmez. Süren dönem, önceki dönemin yalnızca aynı uzunluktaki kısmıyla karşılaştırılır. Reaktif sınırlar (`energy_inductive_limit_pct` 20, `energy_capacitive_limit_pct` 15) Fabrika ayarları'ndadır, çünkü bağlantı gücüne göre değişir. Sözleşme gücü analizörde (`demand_limit_kw`) tutulur.

**Birim fiyat ve maliyet (V013):** Tek zamanlı tarife. Fiyatlar fabrika + kalem + ay bazında elle girilir (`utilities`, `utility_prices`; `/api/utilities`, `/api/utility-prices`): doğrudan ya da fatura tutarı / miktarı olarak. Yalnızca elektrik (`code = 'electricity'`) maliyete girer; diğer kalemler tüketim verisi gelene kadar yalnızca kayıttır. Fiyatı girilmemiş ay, en son önceki ayın fiyatıyla hesaplanır ve tahmini gösterilir; öncesinde hiç fiyat yoksa o kWh maliyete girmez ve bu belirtilir. Maliyet = ölçülen kWh × birim fiyat; reaktif ceza ve güç bedeli ayrıca hesaplanmaz. kWh/adet, analizöre bağlı makinenin (hurda dahil) toplam üretimine göredir; ikisinin de ölçüldüğü süre kullanılır.

**Sonraki adımlar:** (4) karbon (katsayı bekleniyor); (5) GES, su, hava, buhar, doğalgaz.
