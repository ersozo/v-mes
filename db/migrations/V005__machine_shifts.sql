-- V005: Makine bazında vardiya planı — hangi makine hangi vardiyada üretim yapar.
-- Bir makinenin hiç satırı yoksa bütün aktif vardiyalarda çalıştığı kabul edilir (varsayılan; mevcut
-- makineler ve yeni eklenenler değişmeden çalışır). Satırı varsa yalnızca o vardiyalar planlı süredir;
-- diğer vardiyalardaki duruş kayıp sayılmaz. Atamalar geçmiş tutmaz: raporlar güncel atamayla hesaplanır.

CREATE TABLE dbo.machine_shifts (
    machine_id           int NOT NULL CONSTRAINT fk_machine_shifts_machine REFERENCES dbo.machines (id) ON DELETE CASCADE,
    shift_definition_id  int NOT NULL CONSTRAINT fk_machine_shifts_shift REFERENCES dbo.shift_definitions (id) ON DELETE CASCADE,
    CONSTRAINT pk_machine_shifts PRIMARY KEY (machine_id, shift_definition_id)
);
