// Enerji analizörleri: tipler ve anlık değerlerden türetilen göstergeler (ARCHITECTURE §14.3).

export type MeterState = "ok" | "plc_offline" | "comm_error" | "off" | "stale" | "no_data" | "inactive";

/** vmes: DB_Energy (EnergyMeter.scl); energy_suite: PLC'deki hazır EnS_typeEnergyAdv yapısı */
export type MeterLayout = "vmes" | "energy_suite";

export interface EnergyMeter {
  id: number;
  code: string;
  name: string;
  site_id: number;
  machine_id: number | null;
  machine_code: string | null;
  parent_id: number | null;
  model: string | null;
  is_active: boolean;
  sort_order: number;
  max_power_kw: number;
  /** Sözleşme gücü; demand bununla karşılaştırılır */
  demand_limit_kw: number | null;
  edge_id: number;
  edge_code: string;
  host: string;
  port: number;
  rack: number;
  slot: number;
  poll_ms: number;
  db_number: number;
  meter_index: number;
  db_offset: number;
  layout: MeterLayout;
  /** Birimler, status ve endeks adresi yalnızca energy_suite düzeninde */
  energy_unit: "Wh" | "kWh" | null;
  power_unit: "W" | "kW" | null;
  status_ok: number | null;
  energy_address: string | null;
  state: MeterState;
  error_code: number | null;
  last_seen_ts: string | null;
  last_update_ts: string | null;
  /** Son geçerli ölçüm (W, var, VA, V, A, %, Hz); enerji sayaçları 0,01 kWh */
  values: Record<string, number> | null;
}

export interface EnergyConsumption {
  window: { from: string; to: string; label: string };
  meters: { meter_id: number; kwh: number; gap_kwh: number }[];
}

export type EnergySampleKey = "p_total" | "q_total" | "s_total" | "u_l1n" | "u_l2n" | "u_l3n" | "i_l1" | "i_l2" | "i_l3" | "p_total_max";
export type EnergySample = { ts: string } & Record<EnergySampleKey, number | null>;

export interface EnergyHistory {
  window: { from: string; to: string; label: string };
  step_minutes: number;
  samples: EnergySample[];
  consumption_unit: "hour" | "day";
  /** kwh kesinti payını içermez */
  consumption: { ts: string; kwh: number; gap_kwh: number }[];
  /** kwh kesinti payını içerir */
  totals: { kwh: number; gap_kwh: number; export_kwh: number; inductive_kvarh: number; capacitive_kvarh: number; production_count: number; max_demand_kw: number | null };
}

/** En fazla `digits` ondalıklı Türkçe sayı; değer yoksa "—". */
export function fixed(v: number | null | undefined, digits: number): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return v.toLocaleString("tr-TR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export const kilo = (v: number | null | undefined): number | null => (v === null || v === undefined ? null : v / 1000);

/** Güç faktörü = |P| / S; yük yoksa tanımsız. */
export function powerFactor(p: number | null | undefined, s: number | null | undefined): number | null {
  if (p === null || p === undefined || !s || s <= 0) return null;
  return Math.min(1, Math.abs(p) / s);
}

/** Dengesizlik: ortalamadan en büyük sapma / ortalama (0–1). */
export function unbalance(phases: (number | null | undefined)[]): number | null {
  if (phases.some((x) => x === null || x === undefined)) return null;
  const v = phases as number[];
  const mean = v.reduce((a, b) => a + b, 0) / v.length;
  return mean > 0 ? Math.max(...v.map((x) => Math.abs(x - mean))) / mean : null;
}

/** TIA biçiminde word: 16#80C8 */
export const hexWord = (v: number) => `16#${v.toString(16).toUpperCase().padStart(4, "0")}`;

/** Word girişi: 16#80C8, 0x80C8 veya ondalık. Boş → null, okunamayan → undefined. */
export function parseWord(text: string): number | null | undefined {
  const t = text.trim();
  if (!t) return null;
  const hex = /^(?:16#|0x)([0-9a-f]{1,4})$/i.exec(t);
  const v = hex ? parseInt(hex[1]!, 16) : /^\d{1,5}$/.test(t) ? Number(t) : NaN;
  return v <= 0xffff ? v : undefined;
}

const MIN = 60_000;
const TICK_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 180, 240, 360, 720, 1440].map((m) => m * MIN);

/** Zaman ekseni çizgileri: aralığa en çok `max` tane, yerel saat/gün başına hizalı (veri olmasa da çizilir). */
export function timeTicks(from: number, to: number, max: number, offsetMin = -new Date(from).getTimezoneOffset()): number[] {
  const step = TICK_STEPS.find((s) => (to - from) / s <= max) ?? Math.ceil((to - from) / max / (1440 * MIN)) * 1440 * MIN;
  const shift = offsetMin * MIN;
  const ticks: number[] = [];
  for (let t = Math.ceil((from + shift) / step) * step - shift; t <= to; t += step) ticks.push(t);
  return ticks;
}

/** Toplama giren analizörler: üst sayacı listede (ve aktif) olanlar, üst sayaçta zaten ölçüldüğü için dışarıda kalır. */
export function topLevel<T extends { id: number; parent_id: number | null; is_active: boolean }>(meters: T[]): T[] {
  const active = new Set(meters.filter((m) => m.is_active).map((m) => m.id));
  return meters.filter((m) => m.is_active && (m.parent_id === null || !active.has(m.parent_id)));
}

// --- Rapor ---------------------------------------------------------------

export type EnergyGroup = "quarter" | "hour" | "day" | "month";

export interface EnergyReportPoint {
  label: string;
  from: string;
  to: string;
  /** Kesinti payı dahil */
  kwh: number;
  gap_kwh: number;
  prev_kwh: number | null;
  /** TL; o ay (ve öncesi) için fiyat girilmemişse null */
  cost: number | null;
  gap_cost: number | null;
  prev_cost: number | null;
  max_demand_kw: number | null;
  inductive_kvarh: number;
  capacitive_kvarh: number;
  inductive_ratio: number | null;
  capacitive_ratio: number | null;
}

export interface EnergyReportMeter {
  id: number;
  code: string;
  name: string;
  parent_id: number | null;
  is_active: boolean;
  demand_limit_kw: number | null;
  in_total: boolean;
  kwh: number;
  gap_kwh: number;
  prev_kwh: number | null;
  cost: number | null;
  /** Bağlı makinenin üretimi ve parça başına enerji */
  production_count: number | null;
  kwh_per_piece: number | null;
  /** Önceki dönemin tamamında ölçüm var; yoksa yüzde değişim gösterilmez */
  prev_complete: boolean;
  max_demand_kw: number | null;
  max_demand_ts: string | null;
  inductive_ratio: number | null;
  capacitive_ratio: number | null;
}

export interface EnergyReport {
  window: { from: string; to: string; label: string };
  previous: { from: string; to: string };
  group_by: EnergyGroup;
  summary: Omit<EnergyReportPoint, "label" | "from" | "to" | "gap_cost"> & { unpriced_kwh: number; max_demand_ts: string | null; demand_limit_kw: number | null; prev_complete: boolean };
  limits: { inductive: number; capacitive: number };
  /** source_month ≠ month: fatura girilmemiş, önceki ayın fiyatı kullanıldı (tahmini); null: fiyat yok */
  prices: { month: string; unit_price: number | null; source_month: string | null }[];
  series: EnergyReportPoint[];
  /** Yerel gün × 24 saat; null: veri yok. Bir günden kısa ve 62 günden uzun aralıkta yoktur. */
  heatmap: { date: string; hours: (number | null)[] }[] | null;
  meters: EnergyReportMeter[];
}

/** Aralığın uzunluğuna uygun dönemler; ilki varsayılandır. */
export function groupsFor(days: number): EnergyGroup[] {
  if (days <= 2) return ["hour", "quarter"];
  if (days <= 7) return ["day", "hour", "quarter"];
  if (days <= 31) return ["day", "hour"];
  if (days <= 62) return ["day", "month"];
  return ["month", ...(days <= 400 ? (["day"] as const) : [])];
}

/** Sınıra göre durum; %80'inden sonrası yakın sayılır. */
export function limitState(value: number | null | undefined, limit: number | null | undefined): "ok" | "near" | "over" | null {
  if (value === null || value === undefined || !limit) return null;
  return value > limit ? "over" : value >= limit * 0.8 ? "near" : "ok";
}

/** Maliyet kutusunun açıklaması: kullanılan fiyat ve eksik ya da tahmini aylar. */
export function priceNote(prices: EnergyReport["prices"]): string {
  const list = (months: string[]) => (months.length > 2 ? `${months.length} ay` : months.map((m) => periodText(m)).join(", "));
  const missing = prices.filter((p) => p.unit_price === null).map((p) => p.month);
  const estimated = prices.filter((p) => p.source_month !== null && p.source_month !== p.month).map((p) => p.month);
  if (missing.length && missing.length === prices.length) return "Elektrik birim fiyatı girilmemiş";
  const notes = [
    ...(missing.length ? [`${list(missing)} için fiyat yok; maliyete dahil değil`] : []),
    ...(estimated.length ? [`${list(estimated)} tahmini (${periodText(prices.findLast((p) => p.month === estimated.at(-1))!.source_month!)} fiyatı)`] : []),
  ];
  return notes.join(" · ") || "Ölçülen kWh × aylık birim fiyat";
}

/** Göreli değişim; önceki dönem yoksa veya sıfırsa tanımsız. */
export const change = (now: number, prev: number | null | undefined): number | null => (prev ? (now - prev) / prev : null);

/** 0'dan başlayan eksen için yuvarlak çizgiler (1, 2, 2,5, 5 × 10ⁿ adımla); en üstteki, değerin üstünde kalır. */
export function niceTicks(max: number, count = 4): number[] {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 2.5, 5].find((s) => s * unit >= raw * 0.999) ?? 10) * unit;
  return Array.from({ length: Math.ceil(max / step - 1e-9) + 1 }, (_, i) => Number((i * step).toPrecision(12)));
}

const MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];

/** API dönem etiketi ("2026-12", "2026-12-25", "2026-12-25 14:00") → Türkçe. short: eksende günü tekrar etmeyen kısa biçim. */
export function periodText(label: string, short = false): string {
  const [day = "", clock] = label.split(" ");
  const [y, m, d] = day.split("-");
  if (!d) return `${MONTHS[Number(m) - 1]} ${y}`;
  if (clock) return short ? clock : `${d}.${m}.${y} ${clock}`;
  return short ? `${d}.${m}` : `${d}.${m}.${y}`;
}

/** Üst sayaç altına girintili sıra. Üst sayacı listede olmayanlar en üsttedir. */
export function meterTree<T extends { id: number; parent_id: number | null }>(meters: T[]): { meter: T; depth: number }[] {
  const ids = new Set(meters.map((m) => m.id));
  const out: { meter: T; depth: number }[] = [];
  const walk = (parent: number | null, depth: number) => {
    for (const m of meters) {
      if ((m.parent_id !== null && ids.has(m.parent_id) ? m.parent_id : null) !== parent) continue;
      out.push({ meter: m, depth });
      walk(m.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}
