-- V008: Edge türü (ARCHITECTURE §14.1, aşama 9 — karma edge).
--
-- - hubbox: makinenin yanındaki gateway içindeki Node-RED. MQTT bilgileri akışa yazılır (inline), broker'a TLS ile bağlanır.
-- - local : sunucudaki compose Node-RED'i. PLC'leri fabrika ağından doğrudan okur; MQTT bilgileri Node-RED'in
--           ortam değişkenlerinden gelir (env), broker'a Docker iç ağında bağlanır. Kurulumda en fazla bir tane olur.
--
-- Mevcut kayıtlar hubbox kalır; yalnızca compose Node-RED'ini gösteren (geliştirme) kayıt local'e çevrilir.

ALTER TABLE dbo.edges ADD kind varchar(16) NOT NULL CONSTRAINT df_edges_kind DEFAULT 'hubbox';
GO

ALTER TABLE dbo.edges ADD CONSTRAINT ck_edges_kind CHECK (kind IN ('hubbox', 'local'));

UPDATE dbo.edges SET kind = 'local'
WHERE id = (SELECT MIN(id) FROM dbo.edges WHERE nodered_url LIKE 'http://nodered:%');

CREATE UNIQUE INDEX uq_edges_single_local ON dbo.edges (kind) WHERE kind = 'local';
GO
