// Enerji raporu grafikleri: tüketim (önceki dönemle), demand, reaktif oran ve gün × saat ısı haritası.
import { Fragment, useState } from "react";
import { Bar, CartesianGrid, ComposedChart, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Table } from "../components/ui";
import { fixed, niceTicks, periodText, type EnergyReport, type EnergyReportPoint } from "../lib/energy";
import { num, pct } from "../lib/format";
import { lira } from "../lib/utilities";
import { axisProps, BAR_MAX, gridProps, Legend, SERIES, TooltipBox } from "./common";
import { inkOn, RAMP } from "./Heatmap";

const USED = SERIES[0]!;
const GAP = "var(--state-offline)";
const PREV = SERIES[1]!;
const IND = SERIES[0]!;
const CAP = SERIES[1]!;

const point = (p: unknown) => {
  const x = p as { active?: boolean; payload?: readonly { payload: unknown }[] };
  return x.active ? (x.payload?.[0]?.payload as EnergyReportPoint | undefined) : undefined;
};
/** Birden çok güne yayılan saatlik seride eksen, yalnızca saati değil günü de göstermeli. */
function axisLabel(r: EnergyReport) {
  const multiDay = r.series.length > 0 && r.series[0]!.label.slice(0, 10) !== r.series.at(-1)!.label.slice(0, 10);
  return (label: string) => (multiDay && label.includes(" ") ? `${periodText(label.split(" ")[0]!, true)} ${label.split(" ")[1]}` : periodText(label, true));
}
const margin = { top: 8, right: 16, bottom: 0, left: 4 };

export function consumptionReportLegend(r: EnergyReport | undefined, compare: boolean) {
  const items = [
    { color: USED, label: "Tüketim", shape: "square" as const },
    ...(r && r.summary.gap_kwh > 0 ? [{ color: GAP, label: "Kesinti sonrası (zamanı belirsiz)", shape: "square" as const }] : []),
    ...(compare ? [{ color: PREV, label: "Önceki dönem", shape: "line" as const }] : []),
  ];
  return items.length > 1 ? <Legend items={items} /> : null;
}

export type ConsumptionUnit = "kwh" | "cost";

export function ConsumptionReport({ r, compare, unit }: { r: EnergyReport; compare: boolean; unit: ConsumptionUnit }) {
  const text = (v: number | null) => (unit === "cost" ? lira(v) : `${fixed(v, 1)} kWh`);
  const gap = r.summary.gap_kwh > 0;
  const rows = r.series.map((s) => (unit === "cost"
    ? { ...s, used: s.cost === null ? null : s.cost - (s.gap_cost ?? 0), gapPart: s.gap_cost ?? 0, prev: s.prev_cost }
    : { ...s, used: s.kwh - s.gap_kwh, gapPart: s.gap_kwh, prev: s.prev_kwh }));
  const top: [number, number, number, number] = [4, 4, 0, 0];
  return (
    <ResponsiveContainer width="100%" height={280}>
      <ComposedChart data={rows} margin={margin} barCategoryGap={rows.length > 60 ? 1 : "18%"}>
        <CartesianGrid {...gridProps} />
        <XAxis dataKey="label" {...axisProps} minTickGap={16} tickFormatter={axisLabel(r)} />
        <YAxis {...axisProps} axisLine={false} width={64} tickFormatter={(v: number) => num(v, 1)} />
        <Tooltip cursor={{ fill: "var(--surface-2)" }} content={(p) => {
          const s = point(p) as (typeof rows)[number] | undefined;
          if (!s) return null;
          return <TooltipBox title={periodText(s.label)} rows={[
            { color: USED, label: "Tüketim", value: text(s.used) },
            ...(s.gapPart > 0 ? [{ color: GAP, label: "Kesinti sonrası", value: text(s.gapPart) }] : []),
            ...(compare ? [{ color: PREV, label: "Önceki dönem", value: s.prev === null ? "—" : text(s.prev) }] : []),
          ]} />;
        }} />
        <Bar dataKey="used" stackId="e" fill={USED} maxBarSize={BAR_MAX} radius={gap ? undefined : top} isAnimationActive={false} />
        {gap && <Bar dataKey="gapPart" stackId="e" fill={GAP} maxBarSize={BAR_MAX} radius={top} isAnimationActive={false} />}
        {compare && <Line dataKey="prev" stroke={PREV} strokeWidth={rows.length > 60 ? 1.5 : 2} dot={rows.length < 3} isAnimationActive={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} />}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

const LIMIT = "var(--status-critical)";
/** Sınır değerleri lejantta yazar: grafik içindeki etiket eğrilerin üstüne biniyordu. */
export function demandLegend(r: EnergyReport | undefined) {
  const limit = r?.summary.demand_limit_kw;
  return limit ? <Legend items={[{ color: USED, label: "En yüksek demand", shape: "line" }, { color: LIMIT, label: `Sözleşme gücü ${num(limit)} kW (kesikli)`, shape: "line" }]} /> : null;
}

export function DemandReport({ r }: { r: EnergyReport }) {
  const limit = r.summary.demand_limit_kw;
  const ticks = niceTicks(Math.max(limit ?? 0, ...r.series.map((s) => s.max_demand_kw ?? 0)));
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={r.series} margin={margin}>
        <CartesianGrid {...gridProps} />
        <XAxis dataKey="label" {...axisProps} minTickGap={24} tickFormatter={axisLabel(r)} />
        <YAxis {...axisProps} axisLine={false} width={64} domain={[0, ticks.at(-1)!]} ticks={ticks} tickFormatter={(v: number) => num(v, 1)} />
        <Tooltip cursor={{ stroke: "var(--axis)" }} content={(p) => {
          const s = point(p);
          return s ? <TooltipBox title={periodText(s.label)} rows={[{ color: USED, label: "En yüksek demand", value: `${fixed(s.max_demand_kw, 1)} kW` }]} /> : null;
        }} />
        {limit && <ReferenceLine y={limit} stroke={LIMIT} strokeDasharray="5 4" />}
        <Line dataKey="max_demand_kw" stroke={USED} strokeWidth={2} dot={r.series.length < 3} isAnimationActive={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function reactiveLegend(r: EnergyReport | undefined) {
  const limit = (v: number | undefined) => (v === undefined ? "" : ` (kesikli: sınır ${pct(v, 0)})`);
  return <Legend items={[{ color: IND, label: `Endüktif${limit(r?.limits.inductive)}`, shape: "line" }, { color: CAP, label: `Kapasitif${limit(r?.limits.capacitive)}`, shape: "line" }]} />;
}

export function ReactiveReport({ r }: { r: EnergyReport }) {
  const ticks = niceTicks(Math.max(r.limits.inductive, r.limits.capacitive, ...r.series.flatMap((s) => [s.inductive_ratio ?? 0, s.capacitive_ratio ?? 0])));
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={r.series} margin={margin}>
        <CartesianGrid {...gridProps} />
        <XAxis dataKey="label" {...axisProps} minTickGap={24} tickFormatter={axisLabel(r)} />
        <YAxis {...axisProps} axisLine={false} width={64} domain={[0, ticks.at(-1)!]} ticks={ticks} tickFormatter={(v: number) => pct(v, 0)} />
        <Tooltip cursor={{ stroke: "var(--axis)" }} content={(p) => {
          const s = point(p);
          return s ? <TooltipBox title={periodText(s.label)} rows={[
            { color: IND, label: "Endüktif", value: `${pct(s.inductive_ratio)} · ${fixed(s.inductive_kvarh, 1)} kvarh` },
            { color: CAP, label: "Kapasitif", value: `${pct(s.capacitive_ratio)} · ${fixed(s.capacitive_kvarh, 1)} kvarh` },
          ]} /> : null;
        }} />
        <ReferenceLine y={r.limits.inductive} stroke={IND} strokeDasharray="5 4" />
        <ReferenceLine y={r.limits.capacitive} stroke={CAP} strokeDasharray="5 4" />
        <Line dataKey="inductive_ratio" stroke={IND} strokeWidth={2} dot={r.series.length < 3} isAnimationActive={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} />
        <Line dataKey="capacitive_ratio" stroke={CAP} strokeWidth={2} dot={r.series.length < 3} isAnimationActive={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} />
      </LineChart>
    </ResponsiveContainer>
  );
}

/** Üç grafiğin ortak tablosu: aynı dönemler, yan yana. */
export function EnergySeriesTable({ r, compare }: { r: EnergyReport; compare: boolean }) {
  return (
    <Table className="max-h-[300px] overflow-y-auto">
      <thead>
        <tr><th>Dönem</th><th className="text-right">Tüketim (kWh)</th><th className="text-right">Kesinti sonrası (kWh)</th><th className="text-right">Maliyet</th>{compare && <th className="text-right">Önceki dönem (kWh)</th>}
          <th className="text-right">Demand (kW)</th><th className="text-right">Endüktif</th><th className="text-right">Kapasitif</th></tr>
      </thead>
      <tbody className="tabular">
        {r.series.map((s) => (
          <tr key={s.from}><td>{periodText(s.label)}</td><td className="text-right">{fixed(s.kwh, 1)}</td><td className="text-right">{fixed(s.gap_kwh, 1)}</td><td className="text-right">{lira(s.cost)}</td>
            {compare && <td className="text-right">{fixed(s.prev_kwh, 1)}</td>}
            <td className="text-right">{fixed(s.max_demand_kw, 1)}</td><td className="text-right">{pct(s.inductive_ratio)}</td><td className="text-right">{pct(s.capacitive_ratio)}</td></tr>
        ))}
      </tbody>
    </Table>
  );
}

const HOURS = Array.from({ length: 24 }, (_, i) => i);
const NO_DATA = "repeating-linear-gradient(45deg, transparent 0 4px, var(--grid) 4px 5px)";

export function EnergyHeatmap({ days }: { days: NonNullable<EnergyReport["heatmap"]> }) {
  const [hover, setHover] = useState<{ x: number; y: number; title: string; v: number | null } | null>(null);
  const max = Math.max(0, ...days.flatMap((d) => d.hours.map((h) => h ?? 0)));
  const share = (v: number) => (max > 0 ? Math.min(0.9999, v / max) : 0);
  return (
    <div className="relative overflow-x-auto px-2" onMouseLeave={() => setHover(null)}>
      <div className="grid min-w-[640px] gap-0.5" style={{ gridTemplateColumns: "52px repeat(24, minmax(20px, 1fr))" }}>
        <div />
        {HOURS.map((h) => <div key={h} className="pb-1 text-center text-[11px] text-muted">{String(h).padStart(2, "0")}</div>)}
        {days.map((d) => (
          <Fragment key={d.date}>
            <div className="text-[12px] leading-6 text-ink-2">{periodText(d.date, true)}</div>
            {d.hours.map((v, h) => {
              const title = `${periodText(d.date)} ${String(h).padStart(2, "0")}:00`;
              return (
                <div key={h} className="h-6 rounded-[3px]" aria-label={`${title}: ${v === null ? "veri yok" : `${fixed(v, 1)} kWh`}`}
                  style={v === null ? { background: "var(--surface-2)", backgroundImage: NO_DATA } : { background: RAMP[Math.floor(share(v) * RAMP.length)], color: inkOn(share(v)) }}
                  onMouseEnter={(e) => setHover({ x: e.currentTarget.offsetLeft, y: e.currentTarget.offsetTop, title, v })} />
              );
            })}
          </Fragment>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-muted">
        <span>0</span>
        <div className="flex">{RAMP.map((c) => <span key={c} className="h-2.5 w-6" style={{ background: c }} />)}</div>
        <span>{num(max)} kWh/saat</span>
        <span className="ml-3 inline-block h-2.5 w-6 rounded-[2px]" style={{ backgroundImage: NO_DATA }} />
        <span>veri veya tüketim yok</span>
      </div>
      {hover && (
        <div className="pointer-events-none absolute z-10" style={{ left: Math.max(0, hover.x > 420 ? hover.x - 180 : hover.x + 28), top: hover.y + 26 }}>
          <TooltipBox title={hover.title} rows={[{ label: "Tüketim", value: hover.v === null ? "—" : `${fixed(hover.v, 1)} kWh` }]} />
        </div>
      )}
    </div>
  );
}

export function EnergyHeatmapTable({ days }: { days: NonNullable<EnergyReport["heatmap"]> }) {
  return (
    <Table className="max-h-[360px] overflow-y-auto">
      <thead><tr><th>Gün</th>{HOURS.map((h) => <th key={h} className="text-right">{String(h).padStart(2, "0")}</th>)}</tr></thead>
      <tbody className="tabular">
        {days.map((d) => <tr key={d.date}><td>{periodText(d.date)}</td>{d.hours.map((v, h) => <td key={h} className="text-right">{fixed(v, 1)}</td>)}</tr>)}
      </tbody>
    </Table>
  );
}
