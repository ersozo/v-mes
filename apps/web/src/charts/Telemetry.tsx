import { ChartArea, ChartLine, ChartScatter } from "lucide-react";
import { useMemo } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import type { ChartType } from "../components/ChartCard";
import { num, timeSec } from "../lib/format";
import { axisProps, gridProps, SERIES, TooltipBox } from "./common";
import { type TimeZoom, timeTicks, ZoomSelection } from "./zoom";

/** Çizim alanının kenar boşlukları; yakınlaştırma katmanı çizim alanını bunlarla hizalar. */
const MARGIN = { top: 8, right: 16, bottom: 0, left: 4 };
const Y_AXIS_W = 48;
const X_AXIS_H = 30; // Recharts XAxis varsayılan yüksekliği

export type TelemetryType = "line" | "band" | "dots";
export const TELEMETRY_TYPES: ChartType<TelemetryType>[] = [
  { value: "line", label: "Çizgi", icon: <ChartLine className="size-3.5" /> },
  { value: "band", label: "Min–maks bandı", icon: <ChartArea className="size-3.5" /> },
  { value: "dots", label: "Nokta", icon: <ChartScatter className="size-3.5" /> },
];

export interface TelemetryPoint {
  t: number;
  avg: number;
  min: number;
  max: number;
}

/** Görünen aralıktaki noktalar + her iki yanda bir komşu (çizgi kenara kadar uzansın). */
function clip(points: TelemetryPoint[], from: number, to: number): TelemetryPoint[] {
  let i = points.findIndex((p) => p.t >= from);
  if (i < 0) i = points.length;
  let j = points.findIndex((p) => p.t > to);
  if (j < 0) j = points.length;
  return points.slice(Math.max(0, i - 1), Math.min(points.length, j + 1));
}

/** Grafiğe giden en fazla nokta: çizim alanı genişliği mertebesinde; fazlası görünmez ama çizimi yavaşlatır. */
const MAX_DRAWN = 600;

/** Zaman kovalarında birleştirme: ortalamaların ortalaması, min'lerin min'i, maks'ların maks'ı (sıçramalar kaybolmaz). */
function downsample(points: TelemetryPoint[], n: number): TelemetryPoint[] {
  if (points.length <= n) return points;
  const a = points[0]!.t;
  const w = (points[points.length - 1]!.t - a) / n || 1;
  const out: TelemetryPoint[] = [];
  let cur: (TelemetryPoint & { k: number; c: number }) | null = null;
  for (const p of points) {
    const k = Math.min(n - 1, Math.floor((p.t - a) / w));
    if (!cur || cur.k !== k) {
      if (cur) out.push({ t: cur.t, avg: cur.avg / cur.c, min: cur.min, max: cur.max });
      cur = { t: p.t, avg: p.avg, min: p.min, max: p.max, k, c: 1 };
    } else {
      cur.avg += p.avg;
      cur.c += 1;
      cur.min = Math.min(cur.min, p.min);
      cur.max = Math.max(cur.max, p.max);
    }
  }
  if (cur) out.push({ t: cur.t, avg: cur.avg / cur.c, min: cur.min, max: cur.max });
  return out;
}

/**
 * Tek tag, tek eksen (farklı birimli tag'ler ayrı grafiklerde gösterilir). `zoom` verilirse X ekseni görünen aralığa
 * sabitlenir ve çizim alanında sürükle-seç / tekerlekle yakınlaştırma çalışır.
 */
export function TelemetryChart({ points, type, unit, colorIndex = 0, zoom }: { points: TelemetryPoint[]; type: TelemetryType; unit?: string | null; colorIndex?: number; zoom?: TimeZoom }) {
  const color = SERIES[colorIndex % SERIES.length]!;
  // Yakın değilken kırpmaya gerek yok (tüm veri zaten görünür); memo canlı her tikte bozulmasın
  const from = zoom?.zoomed ? zoom.start : undefined;
  const to = zoom?.zoomed ? zoom.end : undefined;
  const rows = useMemo(
    () => downsample(from !== undefined && to !== undefined ? clip(points, from, to) : points, MAX_DRAWN).map((p) => ({ ...p, range: [p.min, p.max] as [number, number] })),
    [points, from, to],
  );
  // Yakınken etiketler yuvarlak anlara hizalanır; adım dakikanın altındaysa saniye de gösterilir
  const axis = zoom?.zoomed ? timeTicks(zoom.start, zoom.end, 7) : null;
  const tick = (v: number) => {
    const s = timeSec(new Date(v).toISOString());
    return axis && axis.step < 60_000 ? s : s.slice(0, 5);
  };
  const chart = (
    <ResponsiveContainer width="100%" height={180}>
      <ComposedChart data={rows} margin={MARGIN}>
        <CartesianGrid {...gridProps} />
        <XAxis
          dataKey="t"
          type="number"
          scale="time"
          domain={zoom ? [zoom.start, zoom.end] : ["dataMin", "dataMax"]}
          allowDataOverflow={!!zoom}
          height={X_AXIS_H}
          {...axisProps}
          tickFormatter={tick}
          {...(axis ? { ticks: axis.ticks, interval: 0 as const } : { minTickGap: 40 })}
        />
        <YAxis {...axisProps} axisLine={false} width={Y_AXIS_W} domain={["auto", "auto"]} tickFormatter={(v: number) => num(v, 1)} />
        <Tooltip
          // Sürüklerken ipucu seçimi örtmesin
          {...(zoom?.sel ? { active: false } : {})}
          cursor={{ stroke: "var(--axis)" }}
          content={(p) => {
            const r = (p as { active?: boolean; payload?: readonly { payload: TelemetryPoint }[] }).payload?.[0]?.payload;
            if (!(p as { active?: boolean }).active || !r) return null;
            const u = unit ? ` ${unit}` : "";
            return (
              <TooltipBox
                title={timeSec(new Date(r.t).toISOString())}
                rows={[
                  { color, label: "Ortalama", value: `${num(r.avg, 1)}${u}` },
                  ...(r.min !== r.max ? [{ label: "Min / maks", value: `${num(r.min, 1)} / ${num(r.max, 1)}${u}` }] : []),
                ]}
              />
            );
          }}
        />
        {type === "band" && <Area dataKey="range" stroke="none" fill={color} fillOpacity={0.12} isAnimationActive={false} />}
        {type === "dots" ? (
          <Scatter dataKey="avg" fill={color} shape={(props: { cx?: number; cy?: number }) => <circle cx={props.cx} cy={props.cy} r={2.5} fill={color} />} isAnimationActive={false} />
        ) : (
          <Line dataKey="avg" stroke={color} strokeWidth={2} dot={false} isAnimationActive={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} />
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
  if (!zoom) return chart;
  return (
    <div ref={zoom.hostRef} className="relative cursor-crosshair select-none" onClickCapture={zoom.handlers.onClickCapture} onPointerDown={zoom.handlers.onPointerDown} onDoubleClick={zoom.handlers.onDoubleClick}>
      {chart}
      {/* Çizim alanını kaplayan katman: piksel ↔ zaman ölçüsü ve seçim dikdörtgeni; fareyi engellemez */}
      <div
        ref={zoom.trackRef}
        className="pointer-events-none absolute"
        style={{ left: MARGIN.left + Y_AXIS_W, right: MARGIN.right, top: MARGIN.top, bottom: MARGIN.bottom + X_AXIS_H }}
      >
        <ZoomSelection sel={zoom.sel} />
      </div>
    </div>
  );
}
