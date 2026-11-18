-- V006: Fabrika seviyesi ve vardiya planlaması (ARCHITECTURE §14, aşama 8).
--
-- - Fabrika (sites): alanlar ve vardiyalar fabrikaya bağlanır. Bir kurulumda bir ya da iki fabrika bulunur.
-- - Tekil makine: is_standalone işaretli, tek makineli hat (ekranda hat seviyesi gizlenir).
-- - Vardiyalar sürümlüdür: saatler/günler/molalar "şu tarihten itibaren geçerli" (valid_from) sürümlerde tutulur;
--   rapor motoru her gün için o gün geçerli sürümü kullanır. valid_from NULL → başlangıçtan beri.
-- - Çalışma düzeni (work_patterns): fabrikanın vardiyalarından seçilmiş adlı küme ("1 vardiya", "3 vardiya", boş = üretim yok).
-- - Hat planı (line_plans): hat → düzen, başlangıç–bitiş günü (bitiş NULL → süresiz; hattın varsayılan düzeni budur).
--   Aynı hatta aralıklar çakışmaz (API uygular). Plan günü vardiyanın BAŞLADIĞI yerel gündür.
--   Hiç planı olmayan gün → fabrikanın bütün vardiyaları.
--
-- Eski vardiya tanımları ve makine vardiya atamaları korunmaz: aşama 8 sahaya boş veritabanıyla kurulur (2026-11-18 kararı).

CREATE TABLE dbo.sites (
    id          int IDENTITY(1,1) NOT NULL CONSTRAINT pk_sites PRIMARY KEY,
    slug        varchar(64)    NOT NULL CONSTRAINT uq_sites_slug UNIQUE,
    name        nvarchar(100)  NOT NULL,
    sort_order  int            NOT NULL CONSTRAINT df_sites_sort DEFAULT 0,
    CONSTRAINT ck_sites_slug CHECK (slug NOT LIKE '%[^a-z0-9-]%' COLLATE Latin1_General_BIN AND LEN(slug) > 0)
);

-- Varsayılan fabrika; adı arayüzden verilir
INSERT INTO dbo.sites (slug, name) VALUES ('fabrika-1', N'Fabrika 1');

ALTER TABLE dbo.areas ADD site_id int NULL;
ALTER TABLE dbo.lines ADD is_standalone bit NOT NULL CONSTRAINT df_lines_standalone DEFAULT 0;
GO

UPDATE dbo.areas SET site_id = (SELECT MIN(id) FROM dbo.sites);
ALTER TABLE dbo.areas ALTER COLUMN site_id int NOT NULL;
ALTER TABLE dbo.areas ADD CONSTRAINT fk_areas_site FOREIGN KEY (site_id) REFERENCES dbo.sites (id);
CREATE INDEX ix_areas_site ON dbo.areas (site_id);

DROP TABLE dbo.machine_shifts;
DROP TABLE dbo.planned_stop_definitions;
DROP TABLE dbo.shift_definitions;

-- Vardiyanın kalıcı kimliği (çalışma düzenleri buna bağlanır); saatleri sürümlerdedir.
CREATE TABLE dbo.shifts (
    id       int IDENTITY(1,1) NOT NULL CONSTRAINT pk_shifts PRIMARY KEY,
    site_id  int           NOT NULL CONSTRAINT fk_shifts_site REFERENCES dbo.sites (id),
    name     nvarchar(50)  NOT NULL,
    CONSTRAINT uq_shifts_site_name UNIQUE (site_id, name)
);

-- Yerel saat. end_local < start_local ise vardiya gece yarısını aşar.
-- days_mask: vardiyanın BAŞLADIĞI gün; bit0 = Pazartesi ... bit6 = Pazar.
-- Sürüm, bir sonraki sürümün valid_from gününe kadar geçerlidir. Tek NULL'lı sürüme UNIQUE izin verir.
CREATE TABLE dbo.shift_versions (
    id           int IDENTITY(1,1) NOT NULL CONSTRAINT pk_shift_versions PRIMARY KEY,
    shift_id     int      NOT NULL CONSTRAINT fk_shift_versions_shift REFERENCES dbo.shifts (id) ON DELETE CASCADE,
    valid_from   date     NULL,
    start_local  time(0)  NOT NULL,
    end_local    time(0)  NOT NULL,
    days_mask    tinyint  NOT NULL CONSTRAINT df_shift_versions_days DEFAULT 127,
    CONSTRAINT uq_shift_versions UNIQUE (shift_id, valid_from),
    CONSTRAINT ck_shift_versions_days CHECK (days_mask BETWEEN 1 AND 127),
    CONSTRAINT ck_shift_versions_times CHECK (start_local <> end_local)
);

-- Vardiya içindeki tekrarlı planlı duruşlar (mola, yemek...); vardiya sürümüne aittir.
CREATE TABLE dbo.planned_stop_definitions (
    id                int IDENTITY(1,1) NOT NULL CONSTRAINT pk_planned_stop_definitions PRIMARY KEY,
    shift_version_id  int           NOT NULL CONSTRAINT fk_planned_stops_version REFERENCES dbo.shift_versions (id) ON DELETE CASCADE,
    name              nvarchar(50)  NOT NULL,
    start_local       time(0)       NOT NULL,
    duration_minutes  smallint      NOT NULL CONSTRAINT ck_planned_stops_duration CHECK (duration_minutes BETWEEN 1 AND 480)
);

CREATE TABLE dbo.work_patterns (
    id          int IDENTITY(1,1) NOT NULL CONSTRAINT pk_work_patterns PRIMARY KEY,
    site_id     int           NOT NULL CONSTRAINT fk_work_patterns_site REFERENCES dbo.sites (id),
    name        nvarchar(50)  NOT NULL,
    sort_order  int           NOT NULL CONSTRAINT df_work_patterns_sort DEFAULT 0,
    CONSTRAINT uq_work_patterns_site_name UNIQUE (site_id, name)
);

-- Düzende kullanılan vardiya silinemez (409); düzen silinince satırları gider.
CREATE TABLE dbo.work_pattern_shifts (
    pattern_id  int NOT NULL CONSTRAINT fk_pattern_shifts_pattern REFERENCES dbo.work_patterns (id) ON DELETE CASCADE,
    shift_id    int NOT NULL CONSTRAINT fk_pattern_shifts_shift REFERENCES dbo.shifts (id),
    CONSTRAINT pk_work_pattern_shifts PRIMARY KEY (pattern_id, shift_id)
);

CREATE TABLE dbo.line_plans (
    id          int IDENTITY(1,1) NOT NULL CONSTRAINT pk_line_plans PRIMARY KEY,
    line_id     int           NOT NULL CONSTRAINT fk_line_plans_line REFERENCES dbo.lines (id) ON DELETE CASCADE,
    pattern_id  int           NOT NULL CONSTRAINT fk_line_plans_pattern REFERENCES dbo.work_patterns (id),
    start_date  date          NOT NULL,
    end_date    date          NULL,
    created_by  int           NULL CONSTRAINT fk_line_plans_user REFERENCES dbo.users (id),
    created_at  datetime2(3)  NOT NULL CONSTRAINT df_line_plans_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT ck_line_plans_range CHECK (end_date IS NULL OR end_date >= start_date)
);
CREATE INDEX ix_line_plans_line ON dbo.line_plans (line_id, start_date);
