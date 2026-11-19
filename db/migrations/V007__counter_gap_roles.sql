-- V007: Veri kesintisinden sonraki sayaç artışı ayrı türde.
-- Edge bağlantısı koptuğunda PLC saymaya devam eder; bağlantı gelince aradaki bütün üretim tek dakikaya yığılır
-- ve OEE'yi şişirirdi (ör. 840 adet tek dakikada → OEE %275). Ingestion böyle bir artışı "total_gap" /
-- "scrap_gap" olarak yazar: üretim toplamlarına ve iş emri ilerlemesine girer, OEE'ye girmez (zamanı bilinmez).

ALTER TABLE dbo.counter_deltas_1m DROP CONSTRAINT ck_counter_deltas_role;
ALTER TABLE dbo.counter_deltas_1m ADD CONSTRAINT ck_counter_deltas_role
    CHECK (role IN ('total_count', 'scrap_count', 'total_gap', 'scrap_gap'));
