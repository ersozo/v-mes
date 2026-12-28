-- V011: Enerji analizörleri (ARCHITECTURE §14.3).
-- Analizörü PLC okur (Modbus) ve DB_Energy'ye yazar; edge bu DB'yi S7 ile okur. Analizör fabrikaya bağlıdır,
-- makine ilişkisi isteğe bağlıdır. Enerji sayaçları 0,01 kWh / 0,01 kvarh birimindedir.

CREATE TABLE dbo.energy_meters (
    id            int IDENTITY(1,1) NOT NULL CONSTRAINT pk_energy_meters PRIMARY KEY,
    site_id       int            NOT NULL CONSTRAINT fk_energy_meters_site REFERENCES dbo.sites (id),
    machine_id    int            NULL CONSTRAINT fk_energy_meters_machine REFERENCES dbo.machines (id) ON DELETE SET NULL,
    parent_id     int            NULL CONSTRAINT fk_energy_meters_parent REFERENCES dbo.energy_meters (id),  -- üst sayaç (çift toplamı önler)
    code          varchar(64)    NOT NULL CONSTRAINT uq_energy_meters_code UNIQUE,   -- MQTT topic'indeki kod; değişmez
    name          nvarchar(100)  NOT NULL,
    model         nvarchar(100)  NULL,
    is_active     bit            NOT NULL CONSTRAINT df_energy_meters_active DEFAULT 1,
    sort_order    int            NOT NULL CONSTRAINT df_energy_meters_sort DEFAULT 0,
    max_power_kw  int            NOT NULL CONSTRAINT df_energy_meters_power DEFAULT 5000,  -- bunun üstündeki sayaç sıçraması tüketim sayılmaz
    edge_id       int            NOT NULL CONSTRAINT fk_energy_meters_edge REFERENCES dbo.edges (id),
    host          varchar(253)   NOT NULL,
    port          int            NOT NULL CONSTRAINT df_energy_meters_port DEFAULT 102,
    rack          smallint       NOT NULL CONSTRAINT df_energy_meters_rack DEFAULT 0,
    slot          smallint       NOT NULL CONSTRAINT df_energy_meters_slot DEFAULT 1,
    poll_ms       int            NOT NULL CONSTRAINT df_energy_meters_poll DEFAULT 5000,
    db_number     int            NOT NULL,
    meter_index   smallint       NOT NULL CONSTRAINT df_energy_meters_index DEFAULT 1,     -- DB_Energy.Meter[n]
    created_at    datetime2(3)   NOT NULL CONSTRAINT df_energy_meters_created DEFAULT SYSUTCDATETIME(),
    updated_at    datetime2(3)   NOT NULL CONSTRAINT df_energy_meters_updated DEFAULT SYSUTCDATETIME(),
    CONSTRAINT ck_energy_meters_code CHECK (code NOT LIKE '%[^a-z0-9-]%' COLLATE Latin1_General_BIN AND LEN(code) > 0),
    CONSTRAINT ck_energy_meters_port CHECK (port BETWEEN 1 AND 65535),
    CONSTRAINT ck_energy_meters_rack_slot CHECK (rack BETWEEN 0 AND 7 AND slot BETWEEN 0 AND 31),
    CONSTRAINT ck_energy_meters_poll CHECK (poll_ms BETWEEN 1000 AND 60000),
    CONSTRAINT ck_energy_meters_db CHECK (db_number BETWEEN 1 AND 65535),
    CONSTRAINT ck_energy_meters_index CHECK (meter_index BETWEEN 1 AND 409),
    CONSTRAINT ck_energy_meters_power CHECK (max_power_kw BETWEEN 1 AND 1000000),
    CONSTRAINT ck_energy_meters_parent CHECK (parent_id <> id),
    -- HUBBOX arkasındaki PLC'ler aynı IP'yi kullanabilir; bu yüzden edge de anahtardadır
    CONSTRAINT uq_energy_meters_source UNIQUE (edge_id, host, port, db_number, meter_index)
);

-- Son durum ve son değerler (analizör başına tek satır)
CREATE TABLE dbo.energy_meter_status (
    meter_id       int            NOT NULL CONSTRAINT pk_energy_meter_status PRIMARY KEY
                                  CONSTRAINT fk_energy_status_meter REFERENCES dbo.energy_meters (id) ON DELETE CASCADE,
    plc_online     bit            NOT NULL,
    comm_ok        bit            NOT NULL,    -- PLC ↔ analizör haberleşmesi
    error_code     int            NOT NULL,
    last_seen_ts   datetime2(3)   NULL,        -- PLC'den son okuma
    last_update_ts datetime2(3)   NULL,        -- analizörden gelen son yeni ölçüm
    values_json    nvarchar(max)  NULL
);

CREATE TABLE dbo.energy_counter_state (
    meter_id    int           NOT NULL CONSTRAINT fk_energy_counter_state_meter REFERENCES dbo.energy_meters (id) ON DELETE CASCADE,
    kind        varchar(24)   NOT NULL,
    last_value  bigint        NOT NULL,
    last_ts     datetime2(3)  NOT NULL,
    CONSTRAINT pk_energy_counter_state PRIMARY KEY (meter_id, kind)
);

-- 15 dakikalık sayaç artışları; saatlik/günlük/aylık raporlar bundan toplanır.
-- is_gap = 1: veri kesintisinden sonraki artış (tüketim gerçek, zamanı belirsiz; tek saate yığılmış görünmesin).
CREATE TABLE dbo.energy_deltas_15m (
    meter_id   int           NOT NULL CONSTRAINT fk_energy_deltas_meter REFERENCES dbo.energy_meters (id),
    bucket_ts  datetime2(0)  NOT NULL,   -- çeyrek saatin başlangıcı (UTC)
    kind       varchar(24)   NOT NULL,
    is_gap     bit           NOT NULL,
    delta      bigint        NOT NULL,
    CONSTRAINT pk_energy_deltas_15m PRIMARY KEY CLUSTERED (meter_id, bucket_ts, kind, is_gap),
    CONSTRAINT ck_energy_deltas_kind CHECK (kind IN ('e_active_import', 'e_active_export', 'e_reactive_q1', 'e_reactive_q4', 'production_count')),
    CONSTRAINT ck_energy_deltas_delta CHECK (delta > 0)
) WITH (DATA_COMPRESSION = PAGE);

-- Dakikalık ortalamalar (V, A, W, var, VA, %, Hz)
CREATE TABLE dbo.energy_samples_1m (
    meter_id   int           NOT NULL CONSTRAINT fk_energy_samples_meter REFERENCES dbo.energy_meters (id),
    bucket_ts  datetime2(0)  NOT NULL,
    samples    smallint      NOT NULL,
    u_l1n real NULL, u_l2n real NULL, u_l3n real NULL, u_l12 real NULL, u_l23 real NULL, u_l31 real NULL,
    i_l1 real NULL, i_l2 real NULL, i_l3 real NULL,
    p_l1 real NULL, p_l2 real NULL, p_l3 real NULL, p_total real NULL,
    q_l1 real NULL, q_l2 real NULL, q_l3 real NULL, q_total real NULL,
    s_l1 real NULL, s_l2 real NULL, s_l3 real NULL, s_total real NULL,
    thd_u_l1 real NULL, thd_u_l2 real NULL, thd_u_l3 real NULL, thd_i_l1 real NULL, thd_i_l2 real NULL, thd_i_l3 real NULL,
    frequency  real          NULL,
    p_total_max real         NULL,
    CONSTRAINT pk_energy_samples_1m PRIMARY KEY CLUSTERED (meter_id, bucket_ts)
) WITH (DATA_COMPRESSION = PAGE);
CREATE INDEX ix_energy_samples_ts ON dbo.energy_samples_1m (bucket_ts);   -- saklama süresi temizliği

INSERT INTO dbo.plant_settings ([key], value) VALUES ('energy_minute_retention_days', N'365');
GO
