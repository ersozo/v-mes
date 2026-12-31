// Enerji analizörleri: MQTT → sayaç artışları (15 dk), dakikalık ortalamalar ve son durum (ARCHITECTURE §14.3).
//
// - Yalnızca comm_ok ve enabled iken, update_count değişmişse örnek işlenir: PLC analizörü okuyamadığında
//   DB'de kalan eski (veya PLC yeniden başlayınca sıfır) değerler ölçüm sayılmaz.
// - Kesintiden sonraki artış is_gap ile ayrı yazılır: tüketim gerçektir ama zamanı bilinmez.

import {
  ENERGY_COUNTERS,
  ENERGY_MEASUREMENTS,
  energyPayloadSchema,
  meterStatusPayloadSchema,
  tagValueToNumber,
  type EnergyCounter,
} from "@vmes/contracts";
import type { Logger } from "./logger.js";

export interface MeterRecord {
  id: number;
  code: string;
  siteSlug: string;
  maxPowerKw: number;
}

export interface EnergyDelta {
  meterId: number;
  bucket: Date;
  kind: EnergyCounter;
  isGap: boolean;
  delta: number;
}

export interface EnergyCounterRow {
  meterId: number;
  kind: EnergyCounter;
  value: number;
  ts: Date;
}

export interface EnergySample {
  meterId: number;
  bucket: Date;
  samples: number;
  /** Ölçüm → ortalama; örnek yoksa null. ENERGY_MEASUREMENTS sırasında */
  avg: (number | null)[];
  pTotalMax: number | null;
}

export interface MeterStatusRow {
  meterId: number;
  plcOnline: boolean;
  commOk: boolean;
  errorCode: number;
  lastSeen: Date | null;
  lastUpdate: Date | null;
  values: Record<string, number> | null;
}

export interface EnergyBatch {
  deltas: EnergyDelta[];
  counters: EnergyCounterRow[];
  samples: EnergySample[];
  statuses: MeterStatusRow[];
}

export interface EnergyStore {
  writeEnergy(batch: EnergyBatch): Promise<void>;
}

const UDINT = 4_294_967_296;
const QUARTER_MS = 15 * 60_000;
const MINUTE_MS = 60_000;
/** Kısa aralıklarda sınır bunun altına inmez (10 kWh / 1.000 adet). */
const MIN_LIMIT = 1_000;
const MAX_PIECES_PER_SECOND = 100;
const STATUS_INTERVAL_MS = 5_000;
/** DB erişilemezken bellekte tutulacak en fazla dakikalık satır (130 analizörde ~1 gün) */
const MAX_PENDING_SAMPLES = 200_000;

const floor = (ts: Date, ms: number) => new Date(Math.floor(ts.getTime() / ms) * ms);

export type EnergyCounterEvent = "wrap" | "reset" | "anomaly";

/** İki okuma arasındaki sayaç artışı; limit = bu sürede fiziksel olarak mümkün en büyük artış. */
export function counterDelta(prev: number, value: number, limit: number): { delta: number; event?: EnergyCounterEvent } {
  const d = value - prev;
  if (d >= 0) return d > limit ? { delta: 0, event: "anomaly" } : { delta: d };
  // Energy Suite sayaçları (LREAL) 32 biti aşabilir: taşma yalnızca iki değer de UDInt aralığındaysa düşünülür
  if (prev < UDINT && UDINT + d <= limit) return { delta: UDINT + d, event: "wrap" };
  // Sayaç sıfırlandıysa yeni değer kadar tüketilmiştir; büyük bir değere geri düşüş (analizör değişimi) sayılmaz
  return value <= limit ? { delta: value, event: "reset" } : { delta: 0, event: "anomaly" };
}

interface Accumulator {
  meterId: number;
  bucket: Date;
  samples: number;
  sum: number[];
  n: number[];
  pMax: number | null;
}

interface MeterState {
  updateCount: number | null;
  lastTs: number;
  status: MeterStatusRow;
}

export class EnergyIngestor {
  private meters = new Map<string, MeterRecord>();
  private readonly state = new Map<number, MeterState>();
  private readonly counters = new Map<string, EnergyCounterRow>();
  private readonly dirtyCounters = new Set<string>();
  private deltas = new Map<string, EnergyDelta>();
  private readonly open = new Map<string, Accumulator>();
  private closed: EnergySample[] = [];
  private readonly dirtyStatus = new Set<number>();
  private lastStatusWrite = 0;
  private current: Promise<void> | null = null;
  lastError: string | null = null;

  constructor(
    private readonly store: EnergyStore,
    private readonly gapMs: number,
    private readonly log: Logger,
    initial: Iterable<EnergyCounterRow> = [],
  ) {
    for (const row of initial) this.counters.set(`${row.meterId}|${row.kind}`, row);
  }

  setMeters(meters: MeterRecord[]): void {
    this.meters = new Map(meters.map((m) => [m.code, m]));
  }

  /** Kayıtlı analizörün fabrikası (topic doğrulaması için). */
  siteOf(code: string): string | undefined {
    return this.meters.get(code)?.siteSlug;
  }

  get size(): number {
    return this.meters.size;
  }

  private stateOf(meter: MeterRecord): MeterState {
    let s = this.state.get(meter.id);
    if (!s) {
      s = {
        updateCount: null,
        lastTs: 0,
        status: { meterId: meter.id, plcOnline: false, commOk: false, errorCode: 0, lastSeen: null, lastUpdate: null, values: null },
      };
      this.state.set(meter.id, s);
    }
    return s;
  }

  /** Reddedilirse nedenini döner. */
  handleStatus(code: string, json: unknown): string | null {
    const meter = this.meters.get(code);
    if (!meter) return `kayıtlı/aktif olmayan analizör: ${code}`;
    const p = meterStatusPayloadSchema.safeParse(json);
    if (!p.success || p.data.meter_code !== code) return "geçersiz analizör status";
    this.stateOf(meter).status.plcOnline = p.data.online;
    this.changed(meter);
    return null;
  }

  /** Reddedilirse nedenini döner. maxSkewMs: izin verilen ileri tarih. */
  handleTelemetry(code: string, json: unknown, now: number, maxSkewMs: number): string | null {
    const meter = this.meters.get(code);
    if (!meter) return `kayıtlı/aktif olmayan analizör: ${code}`;
    const p = energyPayloadSchema.safeParse(json);
    if (!p.success) return p.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; ");
    if (p.data.meter_code !== code) return "payload meter_code topic ile uyuşmuyor";
    const ts = new Date(p.data.ts);
    if (ts.getTime() > now + maxSkewMs) return "zaman damgası ileri tarihli (edge saati?)";

    const s = this.stateOf(meter);
    if (ts.getTime() <= s.lastTs) return null;
    s.lastTs = ts.getTime();

    const values: Record<string, number> = {};
    for (const [k, v] of Object.entries(p.data.values)) if (v !== undefined) values[k] = tagValueToNumber(v);
    const ok = values.comm_ok === 1 && values.enabled === 1;
    // İlk okumada yalnızca referans alınır: güncel mi yoksa donmuş mu olduğu bilinmez
    const fresh = ok && s.updateCount !== null && values.update_count !== s.updateCount;
    s.updateCount = values.update_count!;

    Object.assign(s.status, { plcOnline: true, commOk: ok, errorCode: values.error_code ?? 0, lastSeen: ts });
    if (fresh) {
      s.status.lastUpdate = ts;
      s.status.values = values;
      this.accumulate(meter, ts, values);
      for (const kind of ENERGY_COUNTERS) if (values[kind] !== undefined) this.observe(meter, kind, values[kind], ts);
    }
    this.changed(meter);
    return null;
  }

  private changed(meter: MeterRecord): void {
    this.dirtyStatus.add(meter.id);
  }

  private observe(meter: MeterRecord, kind: EnergyCounter, value: number, ts: Date): void {
    if (!Number.isInteger(value) || value < 0) return;
    const k = `${meter.id}|${kind}`;
    const prev = this.counters.get(k);
    if (prev && ts.getTime() <= prev.ts.getTime()) return;
    this.counters.set(k, { meterId: meter.id, kind, value, ts });
    this.dirtyCounters.add(k);
    if (!prev) return;

    const elapsedMs = ts.getTime() - prev.ts.getTime();
    // Enerji birimi 0,01 kWh: P kW saniyede P / 36 birim
    const perSecond = kind === "production_count" ? MAX_PIECES_PER_SECOND : meter.maxPowerKw / 36;
    const { delta, event } = counterDelta(prev.value, value, Math.max(MIN_LIMIT, (elapsedMs / 1000) * perSecond));
    if (event) this.log.warn({ meter: meter.code, kind, prev: prev.value, value, event, delta }, "enerji sayacı olayı");
    if (delta === 0) return;
    const isGap = elapsedMs > this.gapMs;
    if (isGap) this.log.warn({ meter: meter.code, kind, delta, gapSeconds: Math.round(elapsedMs / 1000) }, "veri kesintisinden sonra enerji artışı: zamanı belirsiz tüketim olarak yazıldı");
    this.addDelta({ meterId: meter.id, bucket: floor(ts, QUARTER_MS), kind, isGap, delta });
  }

  private addDelta(d: EnergyDelta): void {
    const k = `${d.meterId}|${d.bucket.getTime()}|${d.kind}|${d.isGap}`;
    const e = this.deltas.get(k);
    if (e) e.delta += d.delta;
    else this.deltas.set(k, { ...d });
  }

  private accumulate(meter: MeterRecord, ts: Date, values: Record<string, number>): void {
    const bucket = floor(ts, MINUTE_MS);
    const k = `${meter.id}|${bucket.getTime()}`;
    let a = this.open.get(k);
    if (!a) {
      const zeros = () => ENERGY_MEASUREMENTS.map(() => 0);
      this.open.set(k, (a = { meterId: meter.id, bucket, samples: 0, sum: zeros(), n: zeros(), pMax: null }));
    }
    a.samples++;
    ENERGY_MEASUREMENTS.forEach((m, i) => {
      const v = values[m];
      if (v === undefined) return;
      a.sum[i]! += v;
      a.n[i]!++;
    });
    if (values.p_total !== undefined) a.pMax = Math.max(a.pMax ?? -Infinity, values.p_total);
  }

  /** Biten dakikaları (final ise hepsini) yazılacaklara taşır. Edge gecikmesi için 10 sn pay bırakılır. */
  private closeMinutes(now: number, final: boolean): void {
    for (const [k, a] of this.open) {
      if (!final && a.bucket.getTime() + MINUTE_MS + 10_000 > now) continue;
      this.open.delete(k);
      this.closed.push({ meterId: a.meterId, bucket: a.bucket, samples: a.samples, avg: a.sum.map((s, i) => (a.n[i] ? s / a.n[i]! : null)), pTotalMax: a.pMax });
    }
    if (this.closed.length > MAX_PENDING_SAMPLES) {
      const dropped = this.closed.length - MAX_PENDING_SAMPLES;
      this.closed.splice(0, dropped);
      this.log.error({ dropped }, "enerji tamponu dolu; en eski dakikalık satırlar atıldı");
    }
  }

  async flush(now = Date.now(), final = false): Promise<void> {
    if (this.current) {
      if (!final) return;
      await this.current;
    }
    this.current = this.write(now, final).finally(() => { this.current = null; });
    return this.current;
  }

  private async write(now: number, final: boolean): Promise<void> {
    this.closeMinutes(now, final);
    const statusDue = final || now - this.lastStatusWrite >= STATUS_INTERVAL_MS;
    const statusIds = statusDue ? [...this.dirtyStatus] : [];
    const counterKeys = [...this.dirtyCounters];
    const batch: EnergyBatch = {
      deltas: [...this.deltas.values()],
      counters: counterKeys.map((k) => this.counters.get(k)!),
      samples: this.closed,
      statuses: statusIds.map((id) => ({ ...this.state.get(id)!.status })),
    };
    if (!batch.deltas.length && !batch.counters.length && !batch.samples.length && !batch.statuses.length) return;
    this.deltas = new Map();
    this.dirtyCounters.clear();
    this.closed = [];
    statusIds.forEach((id) => this.dirtyStatus.delete(id));
    try {
      await this.store.writeEnergy(batch);
      if (statusDue) this.lastStatusWrite = now;
      this.lastError = null;
    } catch (err) {
      batch.deltas.forEach((d) => this.addDelta(d));
      counterKeys.forEach((k) => this.dirtyCounters.add(k));
      this.closed = batch.samples.concat(this.closed);
      statusIds.forEach((id) => this.dirtyStatus.add(id));
      this.lastError = String(err);
      this.log.error({ err }, "enerji verisi yazılamadı; bir sonraki denemede tekrar");
    }
  }
}
