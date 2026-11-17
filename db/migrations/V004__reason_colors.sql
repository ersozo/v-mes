-- V004: Duruş nedenine isteğe bağlı renk (zaman çizelgesi ve Pareto'da farklı arızaları ilk bakışta ayırmak için).
-- Değer serbest renk kodu değil, arayüzdeki sabit paletin anahtarıdır; açık/koyu tema tonlarını arayüz belirler.
-- NULL → kategori rengi kullanılır.

ALTER TABLE dbo.downtime_reasons ADD color varchar(16) NULL
    CONSTRAINT ck_downtime_reasons_color CHECK (color IN ('indigo', 'purple', 'magenta', 'pink', 'teal', 'cyan', 'brown', 'olive'));
