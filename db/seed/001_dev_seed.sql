-- Geliştirme verisi (idempotent). Simülatördeki makinelerle birebir eşleşir.
-- S7-1200/1500 simülasyonu: optimize EDİLMEMİŞ DB1, mutlak adresler:
--   DB1.DBD0  DINT  total_count
--   DB1.DBD4  DINT  scrap_count
--   DB1.DBX8.0 BOOL running
--   DB1.DBW10 INT   state_code
--   DB1.DBD12 REAL  (proses değeri 1)
--   DB1.DBD16 REAL  (proses değeri 2)
--   DB1.DBX20.0… BOOL istasyon koşu bitleri (yalnızca montaj-01: 5 seri istasyon)
--   DB100      DB_Energy (docs/plc/EnergyMeter.scl): cnc-01 (10201) ve ana-pano (10205)
--   DB120      Energy Suite yapısı (kW, kWh), ofset 2408; totalIndeks LREAL2538: ust-panel (10206)
--   DB1.DBW24…30 Array[0..3] of WORD alarm bitleri (cnc-01'de "alarm_bits" tag'i; kod listesi aşağıda)

SET NOCOUNT ON;

-- Hiyerarşi (V006'nın oluşturduğu varsayılan fabrika)
DECLARE @site int = (SELECT MIN(id) FROM dbo.sites);

INSERT INTO dbo.areas (site_id, slug, name, sort_order)
SELECT @site, 'talasli-imalat', N'Talaşlı İmalat', 1
WHERE NOT EXISTS (SELECT 1 FROM dbo.areas WHERE slug = 'talasli-imalat');

INSERT INTO dbo.areas (site_id, slug, name, sort_order)
SELECT @site, 'pres', N'Pres Atölyesi', 2
WHERE NOT EXISTS (SELECT 1 FROM dbo.areas WHERE slug = 'pres');

INSERT INTO dbo.areas (site_id, slug, name, sort_order)
SELECT @site, 'montaj', N'Montaj', 3
WHERE NOT EXISTS (SELECT 1 FROM dbo.areas WHERE slug = 'montaj');

INSERT INTO dbo.lines (area_id, slug, name, sort_order)
SELECT a.id, 'hat-1', N'Montaj Hattı 1', 1 FROM dbo.areas a
WHERE a.slug = 'montaj'
  AND NOT EXISTS (SELECT 1 FROM dbo.lines l WHERE l.area_id = a.id AND l.slug = 'hat-1');

INSERT INTO dbo.lines (area_id, slug, name, sort_order)
SELECT a.id, 'hat-1', N'CNC Hattı 1', 1 FROM dbo.areas a
WHERE a.slug = 'talasli-imalat'
  AND NOT EXISTS (SELECT 1 FROM dbo.lines l WHERE l.area_id = a.id AND l.slug = 'hat-1');

INSERT INTO dbo.lines (area_id, slug, name, sort_order)
SELECT a.id, 'hat-1', N'Pres Hattı 1', 1 FROM dbo.areas a
WHERE a.slug = 'pres'
  AND NOT EXISTS (SELECT 1 FROM dbo.lines l WHERE l.area_id = a.id AND l.slug = 'hat-1');

-- Edge: geliştirmede compose'daki Node-RED
INSERT INTO dbo.edges (code, name, kind, nodered_url)
SELECT 'edge-01', N'Geliştirme Node-RED', 'local', 'http://nodered:1880'
WHERE NOT EXISTS (SELECT 1 FROM dbo.edges WHERE code = 'edge-01');

-- Makineler: üç farklı durum/hurda kaynağı kombinasyonu
DECLARE @cnc_line int = (SELECT l.id FROM dbo.lines l JOIN dbo.areas a ON a.id = l.area_id WHERE a.slug = 'talasli-imalat' AND l.slug = 'hat-1');
DECLARE @pres_line int = (SELECT l.id FROM dbo.lines l JOIN dbo.areas a ON a.id = l.area_id WHERE a.slug = 'pres' AND l.slug = 'hat-1');
DECLARE @montaj_line int = (SELECT l.id FROM dbo.lines l JOIN dbo.areas a ON a.id = l.area_id WHERE a.slug = 'montaj' AND l.slug = 'hat-1');

INSERT INTO dbo.machines (line_id, code, name, state_source, scrap_source, sort_order)
SELECT v.line_id, v.code, v.name, v.state_source, v.scrap_source, v.sort_order
FROM (VALUES
    (@cnc_line,  'cnc-01',  N'CNC Torna 01',  'tag',     'plc',    1),
    (@cnc_line,  'cnc-02',  N'CNC Freze 02',  'tag',     'manual', 2),
    (@pres_line, 'pres-01', N'Eksantrik Pres 01', 'counter', 'plc', 1),
    (@montaj_line, 'montaj-01', N'Gövde Montaj 01', 'tag', 'manual', 1)
) v (line_id, code, name, state_source, scrap_source, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM dbo.machines m WHERE m.code = v.code);

UPDATE dbo.machines SET counter_idle_seconds = 30 WHERE code = 'pres-01' AND counter_idle_seconds = 120;

-- PLC konfigürasyonları (simülatör: host "simulator", makine başına ayrı port)
INSERT INTO dbo.machine_plc_configs (machine_id, edge_id, host, port, rack, slot, poll_ms, tags_json)
SELECT m.id, (SELECT id FROM dbo.edges WHERE code = 'edge-01'), 'simulator', v.port, 0, 1, 1000, v.tags_json
FROM (VALUES
    ('cnc-01', 10201, N'[
        {"name":"total_count","address":"DB1,DINT0","role":"total_count","unit":"pcs"},
        {"name":"scrap_count","address":"DB1,DINT4","role":"scrap_count","unit":"pcs"},
        {"name":"running","address":"DB1,X8.0","role":"running"},
        {"name":"state_code","address":"DB1,INT10","role":"state_code"},
        {"name":"spindle_temp","address":"DB1,REAL12","role":"process","unit":"°C"},
        {"name":"spindle_load","address":"DB1,REAL16","role":"process","unit":"%"},
        {"name":"alarms","address":"DB1,WORD24.4","role":"alarm_bits"}
    ]'),
    ('cnc-02', 10202, N'[
        {"name":"total_count","address":"DB1,LREAL32","role":"total_count","unit":"pcs"},
        {"name":"running","address":"DB1,X8.0","role":"running"},
        {"name":"spindle_temp","address":"DB1,REAL12","role":"process","unit":"°C"},
        {"name":"spindle_load","address":"DB1,REAL16","role":"process","unit":"%"}
    ]'),
    ('pres-01', 10203, N'[
        {"name":"total_count","address":"DB1,DINT0","role":"total_count","unit":"pcs"},
        {"name":"scrap_count","address":"DB1,DINT4","role":"scrap_count","unit":"pcs"},
        {"name":"oil_pressure","address":"DB1,REAL12","role":"process","unit":"bar"},
        {"name":"tonnage","address":"DB1,REAL16","role":"process","unit":"t"}
    ]'),
    ('montaj-01', 10204, N'[
        {"name":"total_count","address":"DB1,DINT0","role":"total_count","unit":"pcs"},
        {"name":"running","address":"DB1,X8.0","role":"running"},
        {"name":"ist1_kosu","address":"DB1,X20.0","role":"process","station":1,"station_signal":"running"},
        {"name":"ist2_kosu","address":"DB1,X20.1","role":"process","station":2,"station_signal":"running"},
        {"name":"ist3_kosu","address":"DB1,X20.2","role":"process","station":3,"station_signal":"running"},
        {"name":"ist4_kosu","address":"DB1,X20.3","role":"process","station":4,"station_signal":"running"},
        {"name":"ist5_kosu","address":"DB1,X20.4","role":"process","station":5,"station_signal":"running"}
    ]')
) v (code, port, tags_json)
JOIN dbo.machines m ON m.code = v.code
WHERE NOT EXISTS (SELECT 1 FROM dbo.machine_plc_configs c WHERE c.machine_id = m.id);

-- Ürünler ve ideal çevrim süreleri
INSERT INTO dbo.products (code, name)
SELECT v.code, v.name FROM (VALUES
    ('mil-a100',  N'Mil A100'),
    ('flans-b20', N'Flanş B20'),
    ('braket-c5', N'Braket C5'),
    ('govde-d7',  N'Gövde D7')
) v (code, name)
WHERE NOT EXISTS (SELECT 1 FROM dbo.products p WHERE p.code = v.code);

INSERT INTO dbo.product_machine_rates (product_id, machine_id, ideal_cycle_seconds)
SELECT p.id, m.id, v.cycle
FROM (VALUES
    ('mil-a100',  'cnc-01', 45.0),
    ('flans-b20', 'cnc-01', 60.0),
    ('mil-a100',  'cnc-02', 50.0),
    ('flans-b20', 'cnc-02', 40.0),
    ('braket-c5', 'pres-01', 2.5),
    ('govde-d7',  'montaj-01', 20.0)
) v (product_code, machine_code, cycle)
JOIN dbo.products p ON p.code = v.product_code
JOIN dbo.machines m ON m.code = v.machine_code
WHERE NOT EXISTS (SELECT 1 FROM dbo.product_machine_rates r WHERE r.product_id = p.id AND r.machine_id = m.id);

-- Çalışan iş emirleri (performans hesabı için ideal çevrim süresi gerekir).
-- Hiç iş emri olmayan makineye; makinenin oluşturulmasından beri çalışıyor sayılır.
DECLARE @orders TABLE (id int, machine_id int, start_ts datetime2(3));
INSERT INTO dbo.production_orders (order_no, product_id, machine_id, target_qty, status, started_at)
OUTPUT inserted.id, inserted.machine_id, inserted.started_at INTO @orders
SELECT 'IE-DEV-' + m.code, p.id, m.id, v.target, 'running', m.created_at
FROM (VALUES
    ('cnc-01',    'mil-a100',  5000),
    ('cnc-02',    'flans-b20', 5000),
    ('pres-01',   'braket-c5', 100000),
    ('montaj-01', 'govde-d7',  20000)
) v (machine_code, product_code, target)
JOIN dbo.machines m ON m.code = v.machine_code
JOIN dbo.products p ON p.code = v.product_code
WHERE NOT EXISTS (SELECT 1 FROM dbo.production_orders o WHERE o.machine_id = m.id);

INSERT INTO dbo.production_order_runs (production_order_id, machine_id, start_ts)
SELECT id, machine_id, start_ts FROM @orders;

-- Duruş nedenleri
INSERT INTO dbo.downtime_reasons (code, name, category, sort_order)
SELECT v.code, v.name, v.category, v.sort_order FROM (VALUES
    ('ARIZA-MEK',  N'Mekanik arıza',        'unplanned',  1),
    ('ARIZA-ELK',  N'Elektrik arızası',     'unplanned',  2),
    ('MALZEME',    N'Malzeme bekleme',      'unplanned',  3),
    ('OPERATOR',   N'Operatör yok',         'unplanned',  4),
    ('KALITE',     N'Kalite kontrol / ayar', 'unplanned', 5),
    ('TAKIM',      N'Takım değişimi',       'changeover', 6),
    ('URUN-DEG',   N'Ürün değişimi (setup)', 'changeover', 7),
    ('BAKIM-PLN',  N'Planlı bakım',         'planned',    8),
    ('MOLA',       N'Mola / yemek',         'planned',    9),
    ('TOPLANTI',   N'Toplantı / eğitim',    'planned',   10)
) v (code, name, category, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM dbo.downtime_reasons r WHERE r.code = v.code);

-- Vardiyalar (3 vardiya, Pazartesi–Cumartesi = 63), başlangıçtan beri geçerli tek sürüm
INSERT INTO dbo.shifts (site_id, name)
SELECT @site, v.name FROM (VALUES (N'Vardiya 1'), (N'Vardiya 2'), (N'Vardiya 3')) v (name)
WHERE NOT EXISTS (SELECT 1 FROM dbo.shifts s WHERE s.site_id = @site AND s.name = v.name);

INSERT INTO dbo.shift_versions (shift_id, valid_from, start_local, end_local, days_mask)
SELECT s.id, NULL, v.s, v.e, 63 FROM (VALUES
    (N'Vardiya 1', CAST('08:00' AS time(0)), CAST('16:00' AS time(0))),
    (N'Vardiya 2', CAST('16:00' AS time(0)), CAST('00:00' AS time(0))),
    (N'Vardiya 3', CAST('00:00' AS time(0)), CAST('08:00' AS time(0)))
) v (name, s, e)
JOIN dbo.shifts s ON s.site_id = @site AND s.name = v.name
WHERE NOT EXISTS (SELECT 1 FROM dbo.shift_versions sv WHERE sv.shift_id = s.id);

INSERT INTO dbo.planned_stop_definitions (shift_version_id, name, start_local, duration_minutes)
SELECT sv.id, v.stop_name, v.start_local, v.duration
FROM (VALUES
    (N'Vardiya 1', N'Yemek', CAST('12:00' AS time(0)), 30),
    (N'Vardiya 2', N'Yemek', CAST('20:00' AS time(0)), 30),
    (N'Vardiya 3', N'Yemek', CAST('04:00' AS time(0)), 30)
) v (shift_name, stop_name, start_local, duration)
JOIN dbo.shifts s ON s.site_id = @site AND s.name = v.shift_name
JOIN dbo.shift_versions sv ON sv.shift_id = s.id AND sv.valid_from IS NULL
WHERE NOT EXISTS (SELECT 1 FROM dbo.planned_stop_definitions p WHERE p.shift_version_id = sv.id AND p.name = v.stop_name);

-- Çalışma düzenleri (plan girilmemiş hatlar bütün vardiyalarda çalışır; düzenler planlama ekranında seçilir)
INSERT INTO dbo.work_patterns (site_id, name, sort_order)
SELECT @site, v.name, v.so FROM (VALUES (N'1 vardiya', 1), (N'2 vardiya', 2), (N'3 vardiya', 3), (N'Üretim yok', 4)) v (name, so)
WHERE NOT EXISTS (SELECT 1 FROM dbo.work_patterns p WHERE p.site_id = @site AND p.name = v.name);

INSERT INTO dbo.work_pattern_shifts (pattern_id, shift_id)
SELECT p.id, s.id
FROM (VALUES (N'1 vardiya', N'Vardiya 1'), (N'2 vardiya', N'Vardiya 1'), (N'2 vardiya', N'Vardiya 2'),
             (N'3 vardiya', N'Vardiya 1'), (N'3 vardiya', N'Vardiya 2'), (N'3 vardiya', N'Vardiya 3')) v (pattern, shift)
JOIN dbo.work_patterns p ON p.site_id = @site AND p.name = v.pattern
JOIN dbo.shifts s ON s.site_id = @site AND s.name = v.shift
WHERE NOT EXISTS (SELECT 1 FROM dbo.work_pattern_shifts x WHERE x.pattern_id = p.id AND x.shift_id = s.id);
-- Alarm bitleri (ARCHITECTURE §14.2): önceden kurulmuş geliştirme veritabanlarında da cnc-01'e alarm tag'i eklenir
UPDATE c SET tags_json = JSON_MODIFY(c.tags_json, 'append $',
    JSON_QUERY(N'{"name":"alarms","address":"DB1,WORD24.4","role":"alarm_bits"}'))
FROM dbo.machine_plc_configs c JOIN dbo.machines m ON m.id = c.machine_id
WHERE m.code = 'cnc-01' AND c.tags_json NOT LIKE '%alarm_bits%';

-- LReal sayaç: cnc-02 toplam adedi simülatörün LReal kopyasından okur (DB1,LREAL32); önceden kurulmuş
-- geliştirme veritabanlarında da güncellenir
UPDATE c SET tags_json = REPLACE(c.tags_json, N'"address":"DB1,DINT0","role":"total_count"', N'"address":"DB1,LREAL32","role":"total_count"')
FROM dbo.machine_plc_configs c JOIN dbo.machines m ON m.id = c.machine_id
WHERE m.code = 'cnc-02' AND c.tags_json LIKE N'%"address":"DB1,DINT0","role":"total_count"%';

-- cnc-01 kod listesi (simülatördeki STOP_ALARMS / WARNING_ALARM ile aynı; WinCC alarm ID'si gibi):
--   tetik biti 8 → DBX24.0, 9 → DBX24.1, 10 → DBX24.2 (duruş alarmları), 16 → DBX27.0 (uyarı)
--   3 bilinçli olarak eşlenmemiştir (eşlenmemiş kod akışını görmek için).
INSERT INTO dbo.machine_fault_codes (machine_id, code, plc_text, plc_group, bit_address, counts_as_stop, reason_id)
SELECT m.id, v.code, v.txt, v.grp, v.addr, v.stop, r.id
FROM (VALUES
    (1,  N'ALM[001]: Kesici takım kırıldı',   N'Takım',   'DB1,X24.0', 1, 'ARIZA-MEK'),
    (2,  N'ALM[002]: İş mili sürücü hatası', N'Sürücü',  'DB1,X24.1', 1, 'ARIZA-ELK'),
    (3,  N'ALM[003]: Malzeme yok',           N'Besleme', 'DB1,X24.2', 1, NULL),
    (17, N'ALM[017]: Yağ seviyesi düşük',    N'Yağlama', 'DB1,X27.0', 0, NULL)
) v (code, txt, grp, addr, stop, reason)
JOIN dbo.machines m ON m.code = 'cnc-01'
LEFT JOIN dbo.downtime_reasons r ON r.code = v.reason
WHERE NOT EXISTS (SELECT 1 FROM dbo.machine_fault_codes f WHERE f.machine_id = m.id AND f.code = v.code);
GO

-- Enerji analizörleri: biri makinenin PLC'sinde, biri makineden bağımsız fabrika analizörü
INSERT INTO dbo.energy_meters (site_id, machine_id, code, name, model, edge_id, host, port, db_number, sort_order)
SELECT s.id, m.id, v.code, v.name, N'Siemens SENTRON PAC3220', e.id, 'simulator', v.port, 100, v.sort_order
FROM (VALUES
    ('ana-pano',       N'Ana Pano',          CAST(NULL AS varchar(64)), 10205, 1),
    ('cnc-01-enerji',  N'CNC-01 Analizörü',  'cnc-01',                  10201, 2)
) v (code, name, machine_code, port, sort_order)
CROSS JOIN (SELECT MIN(id) AS id FROM dbo.sites) s
JOIN dbo.edges e ON e.code = 'edge-01'
LEFT JOIN dbo.machines m ON m.code = v.machine_code
WHERE NOT EXISTS (SELECT 1 FROM dbo.energy_meters x WHERE x.code = v.code);
INSERT INTO dbo.energy_meters (site_id, code, name, model, edge_id, host, port, db_number, db_offset, layout, energy_unit, power_unit, energy_address, sort_order)
SELECT s.id, 'ust-panel', N'Üst Panel Hattı', N'Siemens Energy Suite', e.id, 'simulator', 10206, 120, 2408, 'energy_suite', 'kWh', 'kW', 'DB120,LREAL2538', 3
FROM (SELECT MIN(id) AS id FROM dbo.sites) s JOIN dbo.edges e ON e.code = 'edge-01'
WHERE NOT EXISTS (SELECT 1 FROM dbo.energy_meters x WHERE x.code = 'ust-panel');
UPDATE c SET parent_id = p.id FROM dbo.energy_meters c JOIN dbo.energy_meters p ON p.code = 'ana-pano'
WHERE c.code IN ('cnc-01-enerji', 'ust-panel') AND c.parent_id IS NULL;
GO
