-- V012: Enerji raporları (ARCHITECTURE §14.3): sözleşme gücü ve reaktif enerji sınırları.

-- Elektrik sözleşmesindeki güç (kW); boşsa demand yalnızca gösterilir, sınırla karşılaştırılmaz
ALTER TABLE dbo.energy_meters ADD demand_limit_kw int NULL
    CONSTRAINT ck_energy_meters_demand_limit CHECK (demand_limit_kw BETWEEN 1 AND 1000000);
GO

-- Aylık reaktif / aktif enerji oranı sınırları (%). Bağlantı gücüne göre değişir; Fabrika ayarları'ndan düzenlenir.
INSERT INTO dbo.plant_settings ([key], value) VALUES
    ('energy_inductive_limit_pct', N'20'),
    ('energy_capacitive_limit_pct', N'15');
GO
