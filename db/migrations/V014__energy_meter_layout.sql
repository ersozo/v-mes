-- V014: Analizör DB düzeni (ARCHITECTURE §14.3). PLC'de hazır bulunan Energy Suite yapısı
-- ("EnS_typeEnergyAdvanced") herhangi bir DB'nin herhangi bir ofsetinden doğrudan okunabilir.

ALTER TABLE dbo.energy_meters ADD
    layout          varchar(16)  NOT NULL CONSTRAINT df_energy_meters_layout DEFAULT 'vmes',   -- vmes (DB_Energy) | energy_suite
    db_offset       int          NOT NULL CONSTRAINT df_energy_meters_offset DEFAULT 0,        -- yapının DB içindeki başlangıç baytı
    -- Aşağıdakiler yalnızca energy_suite içindir
    energy_unit     varchar(3)   NULL,   -- enerji sayaçlarının birimi: Wh | kWh
    power_unit      varchar(2)   NULL,   -- güçlerin birimi: W | kW
    status_ok       int          NULL,   -- haberleşme sağlıklıyken status değeri; NULL = status değerlendirilmez
    energy_address  varchar(32)  NULL;   -- tüketim sayacı yapının dışındaysa adresi (ör. DB120,LREAL2538)
GO

ALTER TABLE dbo.energy_meters ADD
    CONSTRAINT ck_energy_meters_layout CHECK (layout IN ('vmes', 'energy_suite')),
    CONSTRAINT ck_energy_meters_offset CHECK (db_offset BETWEEN 0 AND 65534 AND db_offset % 2 = 0),
    CONSTRAINT ck_energy_meters_units CHECK (energy_unit IN ('Wh', 'kWh') AND power_unit IN ('W', 'kW')),
    CONSTRAINT ck_energy_meters_units_set CHECK (layout = 'vmes' OR (energy_unit IS NOT NULL AND power_unit IS NOT NULL)),
    CONSTRAINT ck_energy_meters_status_ok CHECK (status_ok BETWEEN 0 AND 65535);

-- Aynı DB'de farklı ofsetlerde birden çok analizör olabilir
ALTER TABLE dbo.energy_meters DROP CONSTRAINT uq_energy_meters_source;
ALTER TABLE dbo.energy_meters ADD CONSTRAINT uq_energy_meters_source UNIQUE (edge_id, host, port, db_number, db_offset, meter_index);
GO
