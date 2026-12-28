// Enerji grafikleri: ölçüm eğrileri (tek birim, tek eksen) ve tüketim sütunları.
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Table } from "../components/ui";
import { fixed, timeTicks, type EnergyHistory, type EnergySample, type EnergySampleKey } from "../lib/energy";
import { date, dateTime, num, time } from "../lib/format";
import { axisProps, BAR_MAX, gridProps, Legend, SERIES, TooltipBox } from "./common";

export type EnergyMeasure = "power" | "voltage" | "current" | "pf";

interface Series { label: string; color: string; value: (s: EnergySample) => number | null }
const phase = (keys: EnergySampleKey[]): Series[] => keys.map((k, i) => ({ label: `L${i + 1}`, color: SERIES[i]!, value: (s) => s[k] }));
const kw = (k: EnergySampleKey) => (s: EnergySample) => (s[k] === null ? null : s[k] / 1000);

export const MEASURES: Record<EnergyMeasure, { label: string; unit: string; digits: number; series: Series[] }> = {
  power: { label: "Güç", unit: "kW", digits: 1, series: [
    { label: "Ortalama", color: SERIES[0]!, value: kw("p_total") },
    { label: "En yüksek", color: SERIES[1]!, value: kw("p_total_max") },
  ] },
  current: { label: "Akım", unit: "A", digits: 1, series: phase(["i_l1", "i_l2", "i_l3"]) },
  voltage: { label: "Gerilim", unit: "V", digits: 1, series: phase(["u_l1n", "u_l2n", "u_l3n"]) },
  pf: { label: "Güç faktörü", unit: "", digits: 2, series: [
    { label: "Güç faktörü", color: SERIES[0]!, value: (s) => (s.p_total !== null && s.s_total ? Math.min(1, Math.abs(s.p_total) / s.s_total) : null) },
  ] },
};

export function measureLegend(m: EnergyMeasure) {
  const s = MEASURES[m].series;
  return s.length > 1 ? <Legend items={s.map((x) => ({ color: x.color, label: x.label, shape: "line" as const }))} /> : null;
}

const active = (p: unknown) => {
  const x = p as { active?: boolean; payload?: readonly { payload: unknown }[] };
  return x.active ? x.payload?.[0]?.payload : undefined;
};

type Row = { t: number; [k: `v${number}`]: number | null };

/** Eksik kovaların yerine boş nokta koyar: veri olmayan süre düz çizgiyle birleştirilmesin. */
function toRows(h: EnergyHistory, series: Series[]): Row[] {
  const step = h.step_minutes * 60_000;
  const rows: Row[] = [];
  for (const s of h.samples) {
    const t = new Date(s.ts).getTime();
    const prev = rows.at(-1);
    if (prev && t - prev.t > step * 1.5) rows.push({ t: prev.t + step });
    rows.push({ t, ...Object.fromEntries(series.map((x, i) => [`v${i}`, x.value(s)])) });
  }
  return rows;
}

export function EnergyLines({ data, measure }: { data: EnergyHistory; measure: EnergyMeasure }) {
  const m = MEASURES[measure];
  const rows = toRows(data, m.series);
  const long = data.consumption_unit === "day";
  const iso = (t: number) => new Date(t).toISOString();
  const from = new Date(data.window.from).getTime();
  const to = Math.min(new Date(data.window.to).getTime(), Date.now());
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 4 }}>
        <CartesianGrid {...gridProps} />
        <XAxis dataKey="t" type="number" scale="time" domain={[from, to]} {...axisProps} ticks={timeTicks(from, to, 8)} minTickGap={16}
          tickFormatter={(t: number) => (long ? date(iso(t)) : time(iso(t)))} />
        <YAxis {...axisProps} axisLine={false} width={56} domain={measure === "voltage" || measure === "pf" ? ["auto", "auto"] : [(min: number) => Math.min(0, min), "auto"]}
          tickFormatter={(v: number) => (measure === "pf" ? fixed(v, 2) : num(v, 1))} />
        <Tooltip cursor={{ stroke: "var(--axis)" }} content={(p) => {
          const r = active(p) as Row | undefined;
          if (!r) return null;
          return <TooltipBox title={dateTime(iso(r.t))} rows={m.series.map((s, i) => ({ color: s.color, label: s.label, value: `${fixed(r[`v${i}`], m.digits)} ${m.unit}` }))} />;
        }} />
        {m.series.map((s, i) => (
          <Line key={s.label} dataKey={`v${i}`} stroke={s.color} strokeWidth={2} dot={rows.length < 3} isAnimationActive={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function EnergyLinesTable({ data, measure }: { data: EnergyHistory; measure: EnergyMeasure }) {
  const m = MEASURES[measure];
  return (
    <Table className="max-h-[260px] overflow-y-auto">
      <thead><tr><th>Zaman</th>{m.series.map((s) => <th key={s.label} className="text-right">{s.label}{m.unit && ` (${m.unit})`}</th>)}</tr></thead>
      <tbody className="tabular">
        {data.samples.map((s) => <tr key={s.ts}><td>{dateTime(s.ts)}</td>{m.series.map((x) => <td key={x.label} className="text-right">{fixed(x.value(s), m.digits)}</td>)}</tr>)}
      </tbody>
    </Table>
  );
}

const USED = SERIES[0]!;
const GAP = "var(--state-offline)";
const bucketLabel = (d: EnergyHistory, ts: string) => (d.consumption_unit === "day" ? date(ts) : time(ts));

export function consumptionLegend(d: EnergyHistory | undefined) {
  return d && d.totals.gap_kwh > 0
    ? <Legend items={[{ color: USED, label: "Tüketim", shape: "square" }, { color: GAP, label: "Kesinti sonrası (zamanı belirsiz)", shape: "square" }]} />
    : null;
}

export function ConsumptionBars({ data }: { data: EnergyHistory }) {
  const gap = data.totals.gap_kwh > 0;
  const rows = data.consumption.map((c) => ({ ...c, label: bucketLabel(data, c.ts) }));
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 4 }}>
        <CartesianGrid {...gridProps} />
        <XAxis dataKey="label" {...axisProps} minTickGap={16} />
        <YAxis {...axisProps} axisLine={false} width={56} tickFormatter={(v: number) => num(v, 1)} />
        <Tooltip cursor={{ fill: "var(--surface-2)" }} content={(p) => {
          const r = active(p) as (typeof rows)[number] | undefined;
          if (!r) return null;
          return <TooltipBox title={data.consumption_unit === "day" ? r.label : dateTime(r.ts)} rows={[
            { color: USED, label: "Tüketim", value: `${fixed(r.kwh, 2)} kWh` },
            ...(r.gap_kwh > 0 ? [{ color: GAP, label: "Kesinti sonrası", value: `${fixed(r.gap_kwh, 2)} kWh` }] : []),
          ]} />;
        }} />
        <Bar dataKey="kwh" stackId="e" fill={USED} maxBarSize={BAR_MAX} radius={gap ? undefined : [4, 4, 0, 0]} stroke="var(--surface)" strokeWidth={1} isAnimationActive={false} />
        {gap && <Bar dataKey="gap_kwh" stackId="e" fill={GAP} maxBarSize={BAR_MAX} radius={[4, 4, 0, 0]} stroke="var(--surface)" strokeWidth={1} isAnimationActive={false} />}
      </BarChart>
    </ResponsiveContainer>
  );
}

export function ConsumptionTable({ data }: { data: EnergyHistory }) {
  return (
    <Table className="max-h-[220px] overflow-y-auto">
      <thead><tr><th>{data.consumption_unit === "day" ? "Gün" : "Saat"}</th><th className="text-right">Tüketim (kWh)</th><th className="text-right">Kesinti sonrası (kWh)</th></tr></thead>
      <tbody className="tabular">
        {data.consumption.map((c) => <tr key={c.ts}><td>{data.consumption_unit === "day" ? date(c.ts) : dateTime(c.ts)}</td><td className="text-right">{fixed(c.kwh, 2)}</td><td className="text-right">{fixed(c.gap_kwh, 2)}</td></tr>)}
      </tbody>
    </Table>
  );
}
