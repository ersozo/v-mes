-- V013: Aylık birim fiyatlar (ARCHITECTURE §14.3). Kullanıcı her ay faturadan girer; enerji raporu maliyeti bundan hesaplar.

CREATE TABLE dbo.utilities (
    id          int IDENTITY(1,1) NOT NULL CONSTRAINT pk_utilities PRIMARY KEY,
    code        varchar(32)    NULL,          -- yalnızca sistemin tanıdığı kalemler (electricity); kullanıcının eklediklerinde boş
    name        nvarchar(100)  NOT NULL CONSTRAINT uq_utilities_name UNIQUE,
    unit        nvarchar(20)   NOT NULL,
    sort_order  int            NOT NULL CONSTRAINT df_utilities_sort DEFAULT 100
);
CREATE UNIQUE INDEX uq_utilities_code ON dbo.utilities (code) WHERE code IS NOT NULL;

INSERT INTO dbo.utilities (code, name, unit, sort_order) VALUES
    ('electricity', N'Elektrik', N'kWh', 1),
    (NULL, N'Su', N'm³', 2),
    (NULL, N'Doğalgaz', N'Sm³', 3),
    (NULL, N'Buhar', N'ton', 4),
    (NULL, N'Basınçlı hava', N'm³', 5);

CREATE TABLE dbo.utility_prices (
    site_id           int             NOT NULL CONSTRAINT fk_utility_prices_site REFERENCES dbo.sites (id),
    utility_id        int             NOT NULL CONSTRAINT fk_utility_prices_utility REFERENCES dbo.utilities (id),
    month             date            NOT NULL,   -- ayın ilk günü
    unit_price        decimal(18, 6)  NOT NULL,   -- TL / birim
    invoice_quantity  decimal(18, 3)  NULL,       -- faturadan hesaplandıysa miktar ve tutar
    invoice_amount    decimal(18, 2)  NULL,
    note              nvarchar(200)   NULL,
    updated_at        datetime2(3)    NOT NULL CONSTRAINT df_utility_prices_updated DEFAULT SYSUTCDATETIME(),
    updated_by        int             NULL CONSTRAINT fk_utility_prices_user REFERENCES dbo.users (id),
    CONSTRAINT pk_utility_prices PRIMARY KEY (site_id, utility_id, month),
    CONSTRAINT ck_utility_prices_month CHECK (DAY(month) = 1),
    CONSTRAINT ck_utility_prices_price CHECK (unit_price > 0),
    CONSTRAINT ck_utility_prices_invoice CHECK ((invoice_quantity IS NULL AND invoice_amount IS NULL) OR (invoice_quantity > 0 AND invoice_amount > 0))
);
GO
