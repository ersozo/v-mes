-- V010: Alarm bitleri (ARCHITECTURE §14.2 "Alarm bitleri").
--
-- WinCC discrete alarm listesindeki her alarm PLC'de bir bittir. Kod listesinde kod = HMI alarm ID'si;
-- bit_address alarmın mutlak bit adresidir ("DB10,X0.0"). Sayısal arıza kodunda bit_address NULL'dır.
-- - plc_group: WinCC alarm sınıfı/grubu (ör. istasyon); süzme ve raporlama için.
-- - counts_as_stop: 0 = uyarı; duruş nedeni olarak hiç seçilmez (ingestion izlemez).

ALTER TABLE dbo.machine_fault_codes ADD
    bit_address     varchar(24)   NULL,
    plc_group       nvarchar(64)  NULL,
    counts_as_stop  bit           NOT NULL CONSTRAINT df_fault_codes_counts_as_stop DEFAULT 1;
GO

ALTER TABLE dbo.machine_fault_codes ALTER COLUMN plc_text nvarchar(400) NULL;
GO

-- Bir bit makinede tek bir alarma karşılık gelir
CREATE UNIQUE INDEX ux_fault_codes_bit_address ON dbo.machine_fault_codes (machine_id, bit_address)
    WHERE bit_address IS NOT NULL;
GO
