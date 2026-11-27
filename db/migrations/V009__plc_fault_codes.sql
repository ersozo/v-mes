-- V009: PLC arıza kodundan otomatik duruş nedeni (ARCHITECTURE §14.2, aşama 10).
--
-- - machine_fault_codes: makineye özel "PLC arıza kodu → duruş nedeni" listesi. reason_id NULL = kod biliniyor
--   (açıklaması TIA'dan geldi) ama henüz bir nedene bağlanmadı. Neden silinirse eşleme boşa düşer.
-- - downtime_logs.plc_fault_code: ingestion'ın duruş için seçtiği ham kod (operatör nedeni değiştirse de korunur).
-- - downtime_logs.reason_source: nedeni kim atadı ('plc' = eşlemeden otomatik, 'operator' = elle); neden boşsa NULL.

CREATE TABLE dbo.machine_fault_codes (
    machine_id  int            NOT NULL CONSTRAINT fk_fault_codes_machine REFERENCES dbo.machines (id) ON DELETE CASCADE,
    code        int            NOT NULL CONSTRAINT ck_fault_codes_code CHECK (code <> 0),
    plc_text    nvarchar(200)  NULL,
    reason_id   int            NULL CONSTRAINT fk_fault_codes_reason REFERENCES dbo.downtime_reasons (id) ON DELETE SET NULL,
    updated_at  datetime2(3)   NOT NULL CONSTRAINT df_fault_codes_updated DEFAULT SYSUTCDATETIME(),
    updated_by  int            NULL CONSTRAINT fk_fault_codes_user REFERENCES dbo.users (id),
    CONSTRAINT pk_machine_fault_codes PRIMARY KEY (machine_id, code)
);
GO

ALTER TABLE dbo.downtime_logs ADD
    plc_fault_code  int          NULL,
    reason_source   varchar(16)  NULL CONSTRAINT ck_downtime_logs_reason_source CHECK (reason_source IN ('plc', 'operator'));
GO

-- Bugüne kadarki nedenleri operatör atadı
UPDATE dbo.downtime_logs SET reason_source = 'operator' WHERE reason_id IS NOT NULL;

-- Eşlenmemiş kodlar listesi ve geriye dönük uygulama için
CREATE INDEX ix_downtime_logs_fault_code ON dbo.downtime_logs (machine_id, plc_fault_code, start_ts)
    WHERE plc_fault_code IS NOT NULL;
GO
