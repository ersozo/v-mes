// MSSQL erişimi: makine kaydı, toplu telemetri yazımı, sayaç farkları ve durum/duruş kayıtları.

import sql from "mssql";
import { ENERGY_MEASUREMENTS, parseS7Address, tagListSchema, type TagRole } from "@vmes/contracts";
import { COUNTER_MODULUS } from "./counters.js";
import type { Config } from "./config.js";
import type { BucketDelta, CounterRole, StateRow } from "./counters.js";
import type { MachineState } from "./state.js";
import type { EnergyBatch, EnergyCounterRow, MeterRecord } from "./energy.js";
import { bitKeyOfAddress, EMPTY_FAULT_CODES, type FaultCodeMap } from "./faults.js";

export interface MachineRecord {
  id: number;
  code: string;
  lineId: number;
  /** UNS topic'indeki fabrika ve alan (ARCHITECTURE §4; hat topic'te yer almaz) */
  siteSlug: string;
  areaSlug: string;
  edgeId: string;
  stateSource: "tag" | "counter";
  counterIdleSeconds: number;
  scrapSource: "plc" | "manual";
  pollMs: number;
  /** tag adı → rol */
  tagRoles: Map<string, TagRole>;
  /** sayaç tag adı → işaretsiz tipin değer aralığı (taşma hesabı; yalnızca WORD/DWORD) */
  counterModulus: Map<string, number>;
  /** Kod listesinden alarm biti eşlemesi ve duruşa sayılmayan kodlar (§14.2) */
  faultCodes: FaultCodeMap;
}

export interface PlantSettings {
  minDowntimeSeconds: number;
  edgeHeartbeatTimeoutSeconds: number;
}

export interface TelemetryRow {
  machineId: number;
  tag: string;
  ts: Date;
  value: number;
}

export class Store {
  private constructor(private readonly pool: sql.ConnectionPool) {}

  static async connect(cfg: Config): Promise<Store> {
    const pool = new sql.ConnectionPool({
      server: cfg.MSSQL_HOST,
      port: cfg.MSSQL_PORT,
      database: cfg.MSSQL_DB,
      user: cfg.MSSQL_APP_USER,
      password: cfg.MSSQL_APP_PASSWORD,
      pool: { max: 5, min: 1, idleTimeoutMillis: 60_000 },
      options: { encrypt: false, trustServerCertificate: true, useUTC: true },
      requestTimeout: 30_000,
    });
    await pool.connect();
    return new Store(pool);
  }

  async close(): Promise<void> {
    await this.pool.close();
  }

  async ping(): Promise<boolean> {
    try {
      await this.pool.request().query("SELECT 1");
      return true;
    } catch {
      return false;
    }
  }

  // --- Kayıt (registry) ------------------------------------------------------

  async loadMachines(): Promise<{ machines: MachineRecord[]; invalid: { code: string; error: string }[] }> {
    const r = await this.pool.request().query(`
      SELECT m.id, m.code, m.line_id, s.slug AS site_slug, a.slug AS area_slug, e.code AS edge_id,
             m.state_source, m.counter_idle_seconds, m.scrap_source,
             c.poll_ms, c.tags_json
      FROM dbo.machines m
      JOIN dbo.lines l ON l.id = m.line_id
      JOIN dbo.areas a ON a.id = l.area_id
      JOIN dbo.sites s ON s.id = a.site_id
      JOIN dbo.machine_plc_configs c ON c.machine_id = m.id
      JOIN dbo.edges e ON e.id = c.edge_id
      WHERE m.is_active = 1`);

    const faultCodes = await this.loadFaultCodes();
    const machines: MachineRecord[] = [];
    const invalid: { code: string; error: string }[] = [];
    for (const row of r.recordset) {
      // Bozuk JSON tek makineyi atlatır; fırlatırsa bütün kayıt yüklenemez (açılışta servis hiç başlamaz)
      let json: unknown;
      try {
        json = JSON.parse(row.tags_json);
      } catch {
        invalid.push({ code: row.code, error: "tags_json geçerli JSON değil" });
        continue;
      }
      const parsed = tagListSchema.safeParse(json);
      if (!parsed.success) {
        invalid.push({ code: row.code, error: parsed.error.issues.map((i) => i.message).join("; ") });
        continue;
      }
      machines.push({
        id: row.id,
        code: row.code,
        lineId: row.line_id,
        siteSlug: row.site_slug,
        areaSlug: row.area_slug,
        edgeId: row.edge_id,
        stateSource: row.state_source,
        counterIdleSeconds: row.counter_idle_seconds,
        scrapSource: row.scrap_source,
        pollMs: row.poll_ms,
        tagRoles: new Map(parsed.data.map((t) => [t.name, t.role])),
        counterModulus: new Map(
          parsed.data.flatMap((t) => {
            if (t.role !== "total_count" && t.role !== "scrap_count") return [];
            const a = parseS7Address(t.address);
            const mod = a.ok ? COUNTER_MODULUS[a.value.type] : undefined;
            return mod ? [[t.name, mod] as [string, number]] : [];
          }),
        ),
        faultCodes: faultCodes.get(row.id) ?? EMPTY_FAULT_CODES,
      });
    }
    return { machines, invalid };
  }

  /** Makine → alarm biti eşlemesi ve duruşa sayılmayan kodlar. Eşlemenin nedeni SQL'de çözülür (openDowntime). */
  private async loadFaultCodes(): Promise<Map<number, FaultCodeMap>> {
    const r = await this.pool.request().query(`
      SELECT machine_id, code, bit_address, counts_as_stop FROM dbo.machine_fault_codes
      WHERE bit_address IS NOT NULL OR counts_as_stop = 0`);
    const out = new Map<number, { bits: Map<string, number>; ignored: Set<number> }>();
    for (const row of r.recordset) {
      let m = out.get(row.machine_id);
      if (!m) out.set(row.machine_id, (m = { bits: new Map(), ignored: new Set() }));
      const key = row.bit_address ? bitKeyOfAddress(row.bit_address) : null;
      if (key) m.bits.set(key, row.code);
      if (!row.counts_as_stop) m.ignored.add(row.code);
    }
    return out;
  }

  async loadSettings(): Promise<PlantSettings> {
    const r = await this.pool.request().query("SELECT [key], value FROM dbo.plant_settings");
    const map = new Map<string, string>(r.recordset.map((x) => [x.key, x.value]));
    const num = (k: string, d: number) => {
      const v = Number(map.get(k));
      return Number.isFinite(v) && v > 0 ? v : d;
    };
    return {
      minDowntimeSeconds: num("min_downtime_seconds", 60),
      edgeHeartbeatTimeoutSeconds: num("edge_heartbeat_timeout_seconds", 30),
    };
  }

  async loadCounterState(): Promise<StateRow[]> {
    const r = await this.pool.request().query("SELECT machine_id, role, last_value, last_ts FROM dbo.counter_state");
    return r.recordset.map((x) => ({ machineId: x.machine_id, role: x.role as CounterRole, value: Number(x.last_value), ts: x.last_ts }));
  }

  async loadOpenStates(): Promise<{ machineId: number; state: MachineState; since: Date }[]> {
    const r = await this.pool.request().query("SELECT machine_id, state, start_ts FROM dbo.machine_state_intervals WHERE end_ts IS NULL");
    return r.recordset.map((x) => ({ machineId: x.machine_id, state: x.state, since: x.start_ts }));
  }

  async loadOpenDowntimes(): Promise<{ machineId: number; start: Date }[]> {
    const r = await this.pool.request().query("SELECT machine_id, start_ts FROM dbo.downtime_logs WHERE end_ts IS NULL");
    return r.recordset.map((x) => ({ machineId: x.machine_id, start: x.start_ts }));
  }

  // --- Toplu yazım ----------------------------------------------------------

  async insertTelemetry(rows: TelemetryRow[]): Promise<void> {
    if (rows.length === 0) return;
    const table = new sql.Table("dbo.machine_telemetry");
    table.create = false;
    table.columns.add("machine_id", sql.Int, { nullable: false });
    table.columns.add("tag_name", sql.VarChar(64), { nullable: false });
    table.columns.add("ts", sql.DateTime2(3), { nullable: false });
    table.columns.add("value", sql.Float, { nullable: false });
    for (const r of rows) table.rows.add(r.machineId, r.tag, r.ts, r.value);
    await this.pool.request().bulk(table);
  }

  /** Dakikalık farkları ekler (mevcut kovaya toplar) ve son sayaç değerlerini günceller — tek transaction. */
  async upsertCounters(deltas: BucketDelta[], states: StateRow[]): Promise<void> {
    if (deltas.length === 0 && states.length === 0) return;
    const tx = new sql.Transaction(this.pool);
    await tx.begin();
    try {
      if (deltas.length > 0) {
        await new sql.Request(tx).batch(
          "CREATE TABLE #deltas (machine_id int NOT NULL, bucket_ts datetime2(0) NOT NULL, role varchar(16) NOT NULL, delta bigint NOT NULL)",
        );
        const t = new sql.Table("#deltas");
        t.create = false;
        t.columns.add("machine_id", sql.Int, { nullable: false });
        t.columns.add("bucket_ts", sql.DateTime2(0), { nullable: false });
        t.columns.add("role", sql.VarChar(16), { nullable: false });
        t.columns.add("delta", sql.BigInt, { nullable: false });
        for (const d of deltas) t.rows.add(d.machineId, d.bucket, d.role, d.delta);
        await new sql.Request(tx).bulk(t);
        await new sql.Request(tx).batch(`
          MERGE dbo.counter_deltas_1m WITH (HOLDLOCK) AS tgt
          USING (SELECT machine_id, bucket_ts, role, SUM(delta) AS delta FROM #deltas GROUP BY machine_id, bucket_ts, role) AS src
            ON tgt.machine_id = src.machine_id AND tgt.bucket_ts = src.bucket_ts AND tgt.role = src.role
          WHEN MATCHED THEN UPDATE SET delta = tgt.delta + src.delta
          WHEN NOT MATCHED THEN INSERT (machine_id, bucket_ts, role, delta) VALUES (src.machine_id, src.bucket_ts, src.role, src.delta);
          DROP TABLE #deltas;`);
      }
      if (states.length > 0) {
        const req = new sql.Request(tx);
        req.input("json", sql.NVarChar(sql.MAX), JSON.stringify(states.map((s) => ({ m: s.machineId, r: s.role, v: s.value, t: s.ts.toISOString().slice(0, 23) }))));
        await req.query(`
          MERGE dbo.counter_state WITH (HOLDLOCK) AS tgt
          USING (SELECT m, r, v, CAST(t AS datetime2(3)) AS t FROM OPENJSON(@json) WITH (m int, r varchar(16), v bigint, t varchar(30))) AS src
            ON tgt.machine_id = src.m AND tgt.role = src.r
          WHEN MATCHED AND src.t > tgt.last_ts THEN UPDATE SET last_value = src.v, last_ts = src.t
          WHEN NOT MATCHED THEN INSERT (machine_id, role, last_value, last_ts) VALUES (src.m, src.r, src.v, src.t);`);
      }
      await tx.commit();
    } catch (err) {
      await tx.rollback().catch(() => undefined);
      throw err;
    }
  }

  async insertDeadLetter(topic: string, payload: string, error: string): Promise<void> {
    await this.pool
      .request()
      .input("topic", sql.NVarChar(512), topic.slice(0, 512))
      .input("payload", sql.NVarChar(sql.MAX), payload.slice(0, 100_000))
      .input("error", sql.NVarChar(2000), error.slice(0, 2000))
      .query("INSERT INTO dbo.ingest_dead_letters (topic, payload, error) VALUES (@topic, @payload, @error)");
  }

  // --- Durum ve duruş kayıtları --------------------------------------------

  async changeState(machineId: number, to: MachineState, at: Date): Promise<void> {
    await this.pool
      .request()
      .input("m", sql.Int, machineId)
      .input("state", sql.VarChar(16), to)
      .input("at", sql.DateTime2(3), at)
      .query(`
        SET XACT_ABORT ON;
        BEGIN TRAN;
          UPDATE dbo.machine_state_intervals SET end_ts = CASE WHEN start_ts > @at THEN start_ts ELSE @at END
          WHERE machine_id = @m AND end_ts IS NULL;
          INSERT INTO dbo.machine_state_intervals (machine_id, state, start_ts) VALUES (@m, @state, @at);
        COMMIT;`);
  }

  /**
   * Duruş kaydı açar. PLC arıza kodu verilmişse neden makinenin kod listesinden (machine_fault_codes) aynı ifadede
   * atanır; eşleme ingestion'a yüklenmediği için listedeki değişiklikler hemen geçerlidir. Pasif neden atanmaz.
   */
  async openDowntime(machineId: number, start: Date, faultCode: number | null = null): Promise<{ id: number; reasonId: number | null } | null> {
    const r = await this.pool
      .request()
      .input("m", sql.Int, machineId)
      .input("start", sql.DateTime2(3), start)
      .input("code", sql.Int, faultCode)
      .query(`
        INSERT INTO dbo.downtime_logs (machine_id, start_ts, plc_fault_code, reason_id, reason_source)
        OUTPUT inserted.id, inserted.reason_id
        SELECT @m, @start, @code, r.id, CASE WHEN r.id IS NULL THEN NULL ELSE 'plc' END
        FROM (SELECT 1 AS one) x
        LEFT JOIN dbo.machine_fault_codes f ON f.machine_id = @m AND f.code = @code
        LEFT JOIN dbo.downtime_reasons r ON r.id = f.reason_id AND r.is_active = 1
        WHERE NOT EXISTS (SELECT 1 FROM dbo.downtime_logs WHERE machine_id = @m AND end_ts IS NULL);`);
    const row = r.recordset[0];
    return row ? { id: row.id, reasonId: row.reason_id ?? null } : null;
  }

  async closeDowntime(machineId: number, end: Date): Promise<number | null> {
    const r = await this.pool
      .request()
      .input("m", sql.Int, machineId)
      .input("end", sql.DateTime2(3), end)
      .query(`
        UPDATE dbo.downtime_logs SET end_ts = CASE WHEN start_ts > @end THEN start_ts ELSE @end END
        OUTPUT inserted.id
        WHERE machine_id = @m AND end_ts IS NULL;`);
    return r.recordset[0]?.id ?? null;
  }

  // --- Enerji analizörleri --------------------------------------------------

  async loadMeters(): Promise<MeterRecord[]> {
    const r = await this.pool.request().query(`
      SELECT em.id, em.code, em.max_power_kw, s.slug AS site_slug
      FROM dbo.energy_meters em JOIN dbo.sites s ON s.id = em.site_id WHERE em.is_active = 1`);
    return r.recordset.map((x) => ({ id: x.id, code: x.code, siteSlug: x.site_slug, maxPowerKw: x.max_power_kw }));
  }

  async loadEnergyCounters(): Promise<EnergyCounterRow[]> {
    const r = await this.pool.request().query("SELECT meter_id, kind, last_value, last_ts FROM dbo.energy_counter_state");
    return r.recordset.map((x) => ({ meterId: x.meter_id, kind: x.kind, value: Number(x.last_value), ts: x.last_ts }));
  }

  /** Artışlar, sayaç durumu, dakikalık satırlar ve son durum tek transaction'da yazılır; silinmiş analizörün satırları atlanır. */
  async writeEnergy(b: EnergyBatch): Promise<void> {
    const iso = (d: Date | null) => d?.toISOString().slice(0, 23) ?? null;
    const tx = new sql.Transaction(this.pool);
    await tx.begin();
    const run = (json: unknown, query: string) =>
      new sql.Request(tx).input("json", sql.NVarChar(sql.MAX), JSON.stringify(json)).query(query);
    try {
      if (b.deltas.length > 0) {
        await run(b.deltas.map((d) => ({ m: d.meterId, t: iso(d.bucket), k: d.kind, g: d.isGap, d: d.delta })), `
          MERGE dbo.energy_deltas_15m WITH (HOLDLOCK) AS tgt
          USING (SELECT j.* FROM OPENJSON(@json) WITH (m int, t datetime2(0), k varchar(24), g bit, d bigint) j
                 JOIN dbo.energy_meters e ON e.id = j.m) AS src
            ON tgt.meter_id = src.m AND tgt.bucket_ts = src.t AND tgt.kind = src.k AND tgt.is_gap = src.g
          WHEN MATCHED THEN UPDATE SET delta = tgt.delta + src.d
          WHEN NOT MATCHED THEN INSERT (meter_id, bucket_ts, kind, is_gap, delta) VALUES (src.m, src.t, src.k, src.g, src.d);`);
      }
      if (b.counters.length > 0) {
        await run(b.counters.map((c) => ({ m: c.meterId, k: c.kind, v: c.value, t: iso(c.ts) })), `
          MERGE dbo.energy_counter_state WITH (HOLDLOCK) AS tgt
          USING (SELECT j.* FROM OPENJSON(@json) WITH (m int, k varchar(24), v bigint, t datetime2(3)) j
                 JOIN dbo.energy_meters e ON e.id = j.m) AS src
            ON tgt.meter_id = src.m AND tgt.kind = src.k
          WHEN MATCHED THEN UPDATE SET last_value = src.v, last_ts = src.t
          WHEN NOT MATCHED THEN INSERT (meter_id, kind, last_value, last_ts) VALUES (src.m, src.k, src.v, src.t);`);
      }
      const cols = [...ENERGY_MEASUREMENTS, "p_total_max"];
      const typed = cols.map((c) => `${c} real`).join(", ");
      // Yeniden başlatmada aynı dakika iki kez yazılabilir: örneği çok olan kalır
      for (let i = 0; i < b.samples.length; i += 1000) {
        await run(b.samples.slice(i, i + 1000).map((s) => ({
          m: s.meterId, t: iso(s.bucket), n: s.samples, p_total_max: s.pTotalMax, ...Object.fromEntries(ENERGY_MEASUREMENTS.map((c, j) => [c, s.avg[j]])),
        })), `
          MERGE dbo.energy_samples_1m WITH (HOLDLOCK) AS tgt
          USING (SELECT j.* FROM OPENJSON(@json) WITH (m int, t datetime2(0), n smallint, ${typed}) j
                 JOIN dbo.energy_meters e ON e.id = j.m) AS src
            ON tgt.meter_id = src.m AND tgt.bucket_ts = src.t
          WHEN MATCHED AND src.n > tgt.samples THEN UPDATE SET samples = src.n, ${cols.map((c) => `${c} = src.${c}`).join(", ")}
          WHEN NOT MATCHED THEN INSERT (meter_id, bucket_ts, samples, ${cols.join(", ")}) VALUES (src.m, src.t, src.n, ${cols.map((c) => `src.${c}`).join(", ")});`);
      }
      if (b.statuses.length > 0) {
        await run(b.statuses.map((s) => ({
          m: s.meterId, o: s.plcOnline, c: s.commOk, e: s.errorCode, s: iso(s.lastSeen), u: iso(s.lastUpdate), v: s.values && JSON.stringify(s.values),
        })), `
          MERGE dbo.energy_meter_status WITH (HOLDLOCK) AS tgt
          USING (SELECT j.* FROM OPENJSON(@json) WITH (m int, o bit, c bit, e int, s datetime2(3), u datetime2(3), v nvarchar(max)) j
                 JOIN dbo.energy_meters em ON em.id = j.m) AS src
            ON tgt.meter_id = src.m
          WHEN MATCHED THEN UPDATE SET plc_online = src.o, comm_ok = src.c, error_code = src.e,
            last_seen_ts = ISNULL(src.s, tgt.last_seen_ts), last_update_ts = ISNULL(src.u, tgt.last_update_ts), values_json = ISNULL(src.v, tgt.values_json)
          WHEN NOT MATCHED THEN INSERT (meter_id, plc_online, comm_ok, error_code, last_seen_ts, last_update_ts, values_json)
            VALUES (src.m, src.o, src.c, src.e, src.s, src.u, src.v);`);
      }
      await tx.commit();
    } catch (err) {
      await tx.rollback().catch(() => undefined);
      throw err;
    }
  }
}
