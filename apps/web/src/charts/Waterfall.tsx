import { BarChart3, ChartPie, Rows3 } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { ChartType } from "../components/ChartCard";
import { Table } from "../components/ui";
import { duration, pct } from "../lib/format";
import type { OeeMetrics } from "../lib/types";
import { axisProps, gridProps, Legend, TooltipBox } from "./common";

export type WaterfallType = "waterfall" | "stacked" | "donut";
export const WATERFALL_TYPES: ChartType<WaterfallType>[] = [
  { value: "waterfall", label: "Şelale", icon: <BarChart3 className="size-3.5" /> },
  { value: "stacked", label: "Yığılmış", icon: <Rows3 className="size-3.5" /> },
  { value: "donut", label: "Halka", icon: <ChartPie className="size-3.5" /> },
];

const TOTAL = "var(--series-1)";
const LOSS = "var(--series-2)";
const UNKNOWN = "color-mix(in oklab, var(--muted) 45%, var(--surface))";
const UNKNOWN_STEP = "İş emirsiz çalışma";

/** Yalnızca şelale görünümünde; yığılmış ve halka kendi değer listesini gösterir. */
function waterfallLegend(withUnknown: boolean) {
  const items = [{ color: TOTAL, label: "Süre", shape: "square" as const }, { color: LOSS, label: "Kayıp", shape: "square" as const }];
  if (withUnknown) items.push({ color: UNKNOWN, label: "Hızı bilinmeyen", shape: "square" as const });
  return <Legend items={items} />;
}

const STEP_COLOR = { total: TOTAL, loss: LOSS, unknown: UNKNOWN };

interface Step {
  name: string;
  /** unknown: iş emirsiz üretim dilimi — kayıp değil, performans hesabı dışında */
  kind: "total" | "loss" | "unknown";
  value: number;
  base: number;
  share: number;
}

export function lossSteps(m: OeeMetrics): Step[] | null {
  const l = m.losses;
  if (m.planned_seconds <= 0 || l.performance_seconds === null || l.quality_seconds === null || l.fully_productive_seconds === null) return null;
  const P = m.planned_seconds;
  const run = m.run_seconds;
  const unknown = l.unattributed_seconds;
  const net = run - unknown - Math.max(l.performance_seconds, 0);
  const full = l.fully_productive_seconds;
  return [
    { name: "Planlı süre", kind: "total", value: P, base: 0, share: 1 },
    { name: "Duruş kaybı", kind: "loss", value: l.availability_seconds, base: run, share: l.availability_seconds / P },
    { name: "Çalışma", kind: "total", value: run, base: 0, share: run / P },
    ...(unknown > 0 ? [{ name: UNKNOWN_STEP, kind: "unknown" as const, value: unknown, base: run - unknown, share: unknown / P }] : []),
    { name: "Hız kaybı", kind: "loss", value: Math.max(l.performance_seconds, 0), base: net, share: Math.max(l.performance_seconds, 0) / P },
    { name: "Net çalışma", kind: "total", value: net, base: 0, share: net / P },
    { name: "Kalite kaybı", kind: "loss", value: l.quality_seconds, base: full, share: l.quality_seconds / P },
    { name: "Tam verimli", kind: "total", value: full, base: 0, share: full / P },
  ];
}

/** Etiketler üst üste binmesin: her kelime ayrı satır ("Planlı" / "süre"); çok dar kartta eğik tek satır. */
function StepTick({ x, y, payload, angled }: { x?: number | string; y?: number | string; payload?: { value: string }; angled?: boolean }) {
  const label = String(payload?.value ?? "");
  if (angled) {
    return (
      <text x={x} y={y} dy={10} textAnchor="end" fill="var(--muted)" fontSize={11} transform={`rotate(-35, ${x}, ${y})`}>
        {label}
      </text>
    );
  }
  return (
    <text x={x} y={y} textAnchor="middle" fill="var(--muted)" fontSize={11}>
      {label.split(" ").map((w, i) => (
        <tspan key={i} x={x} dy={i === 0 ? 12 : 13}>{w}</tspan>
      ))}
    </text>
  );
}

/** Y ekseni için yuvarlak süre adımları ("2 sa", "4 sa"); "8 sa 20 dk" gibi uzun etiketler dar eksende kırılıyordu. */
const TICK_STEPS = [60, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];
function durationTicks(max: number): number[] {
  const step = TICK_STEPS.find((t) => max / t <= 5) ?? Math.ceil(max / 5 / 86400) * 86400;
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => i * step);
}

/** Kategori başına bu genişlikten (px) azsa etiketler eğik yazılır. */
const MIN_CATEGORY_PX = 48;

interface Part {
  name: string;
  value: number;
  color: string;
}

/** Planlı sürenin dağılımı: tam verimli + üç kayıp (+ varsa iş emirsiz çalışma); toplamı planlı süre. */
function lossParts(steps: Step[]): Part[] {
  const value = (name: string) => steps.find((s) => s.name === name)?.value ?? 0;
  const parts = [
    { name: "Tam verimli", value: value("Tam verimli"), color: TOTAL },
    { name: "Duruş kaybı", value: value("Duruş kaybı"), color: LOSS },
    { name: "Hız kaybı", value: value("Hız kaybı"), color: "color-mix(in oklab, var(--series-2) 70%, var(--surface))" },
    { name: "Kalite kaybı", value: value("Kalite kaybı"), color: "color-mix(in oklab, var(--series-2) 45%, var(--surface))" },
  ];
  if (value(UNKNOWN_STEP) > 0) parts.push({ name: UNKNOWN_STEP, value: value(UNKNOWN_STEP), color: UNKNOWN });
  return parts;
}

function PartList({ parts, total, className }: { parts: Part[]; total: number; className?: string }) {
  return (
    <ul className={className ?? "grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] sm:grid-cols-4"}>
      {parts.map((p) => (
        <li key={p.name} className="flex flex-col">
          <span className="flex items-center gap-1.5 text-ink-2">
            <span className="inline-block size-2.5 rounded-sm" style={{ background: p.color }} aria-hidden />
            {p.name}
          </span>
          <span className="tabular font-medium">{duration(p.value)} · {pct(p.value / total)}</span>
        </li>
      ))}
    </ul>
  );
}

export function WaterfallTable({ metrics }: { metrics: OeeMetrics }) {
  const steps = lossSteps(metrics);
  if (!steps) return <p className="py-6 text-center text-ink-2">Performans hesaplanamadığı için kayıp dağılımı yok.</p>;
  return (
    <Table>
      <thead>
        <tr>
          <th>Adım</th>
          <th className="text-right">Süre</th>
          <th className="text-right">Planlı sürenin</th>
        </tr>
      </thead>
      <tbody className="tabular">
        {steps.map((s) => (
          <tr key={s.name}>
            <td className={s.kind === "total" ? "font-medium" : "pl-6 text-ink-2"}>{s.kind === "total" ? s.name : `− ${s.name}`}</td>
            <td className="text-right">{duration(s.value)}</td>
            <td className="text-right">{pct(s.share)}</td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function Waterfall({ metrics, type }: { metrics: OeeMetrics; type: WaterfallType }) {
  const steps = lossSteps(metrics);
  // Callback ref: kap, veri geldikten veya tür değiştikten sonra da bağlanır
  const [width, setWidth] = useState(0);
  const ro = useRef<ResizeObserver | null>(null);
  const box = useCallback((el: HTMLDivElement | null) => {
    ro.current?.disconnect();
    ro.current = el ? new ResizeObserver(([e]) => setWidth(e!.contentRect.width)) : null;
    if (el) ro.current!.observe(el);
  }, []);
  if (!steps) {
    return <p className="px-3 py-10 text-center text-ink-2">Kayıplar için performans hesaplanabilmeli (iş emri ve ideal çevrim süresi gerekli).</p>;
  }

  const total = metrics.planned_seconds;
  const parts = lossParts(steps);
  const ticks = durationTicks(total);

  if (type === "stacked") {
    // Planlı sürenin tek çubukta dağılımı
    return (
      <div className="px-3 py-6">
        <div className="flex h-8 w-full gap-0.5 overflow-hidden rounded" role="img" aria-label="Planlı sürenin dağılımı">
          {parts.map((p) => (
            <div key={p.name} title={`${p.name}: ${duration(p.value)} (${pct(p.value / total)})`} style={{ width: `${(p.value / total) * 100}%`, background: p.color }} className="first:rounded-l last:rounded-r" />
          ))}
        </div>
        <PartList parts={parts} total={total} className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] sm:grid-cols-4" />
      </div>
    );
  }

  if (type === "donut") {
    // Tam verimli süre / planlı süre = OEE → ortada OEE
    const oee = metrics.oee ?? steps[steps.length - 1]!.value / total;
    return (
      <div className="flex flex-wrap items-center justify-center gap-x-8 gap-y-4 px-3 py-4">
        <div className="relative size-[200px] shrink-0">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              {/* Ortadaki OEE yazısı sonradan çizildiği için tooltip'in önüne geçiyordu: tooltip öne alınır */}
              <Tooltip
                wrapperStyle={{ zIndex: 10 }}
                content={(p) => {
                  const d = (p as { active?: boolean; payload?: readonly { payload: Part }[] }).payload?.[0]?.payload;
                  if (!(p as { active?: boolean }).active || !d) return null;
                  return <TooltipBox title={d.name} rows={[{ color: d.color, label: "Süre", value: duration(d.value) }, { label: "Planlı sürenin", value: pct(d.value / total) }]} />;
                }}
              />
              <Pie data={parts.filter((p) => p.value > 0)} dataKey="value" nameKey="name" innerRadius="70%" outerRadius="100%" startAngle={90} endAngle={-270}
                stroke="var(--surface)" strokeWidth={2} isAnimationActive={false}>
                {parts.filter((p) => p.value > 0).map((p) => <Cell key={p.name} fill={p.color} />)}
              </Pie>
            </PieChart>
          </ResponsiveContainer>
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
            <span className="tabular text-[28px] font-semibold leading-none text-ink">{pct(oee, 1)}</span>
            <span className="mt-1 text-[12px] text-muted">OEE</span>
          </div>
        </div>
        <PartList parts={parts} total={total} className="grid grid-cols-2 gap-x-6 gap-y-3 text-[13px]" />
      </div>
    );
  }

  const angled = width > 0 && width / steps.length < MIN_CATEGORY_PX;
  return (
    <div ref={box}>
      <div className="px-2 pb-1">{waterfallLegend(steps.some((s) => s.kind === "unknown"))}</div>
      <ResponsiveContainer width="100%" height={angled ? 320 : 300}>
        <BarChart data={steps} margin={{ top: 24, right: 12, bottom: 4, left: 4 }} barCategoryGap="22%">
          <CartesianGrid {...gridProps} />
          <XAxis dataKey="name" {...axisProps} interval={0} height={angled ? 56 : 36} tick={<StepTick angled={angled} />} />
          <YAxis {...axisProps} axisLine={false} width={44} domain={[0, ticks[ticks.length - 1]!]} ticks={ticks} tickFormatter={(v: number) => duration(v)} />
          <Tooltip
            cursor={{ fill: "var(--surface-2)" }}
            content={(p) => {
              const s = (p as { active?: boolean; payload?: readonly { payload: Step }[] }).payload?.[0]?.payload;
              if (!(p as { active?: boolean }).active || !s) return null;
              return <TooltipBox title={s.name} rows={[{ label: "Süre", value: duration(s.value) }, { label: "Planlı sürenin", value: pct(s.share) }]} />;
            }}
          />
          {/* Görünmez taban + görünür değer: yüzen kayıp çubukları */}
          <Bar dataKey="base" stackId="w" fill="transparent" isAnimationActive={false} />
          <Bar dataKey="value" stackId="w" maxBarSize={56} radius={[4, 4, 0, 0]} isAnimationActive={false}>
            {steps.map((s) => (
              <Cell key={s.name} fill={STEP_COLOR[s.kind]} />
            ))}
            <LabelList dataKey="share" position="top" formatter={(v: unknown) => pct(v as number, 0)} fill="var(--ink-2)" fontSize={11} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
