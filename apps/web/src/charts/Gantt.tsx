// Durum zaman çizelgesi: makine başına durum bantları, üstlerinde taralı vardiya molaları ve soluk plan dışı zaman,
// altında duruş kayıtları.
import { useState } from "react";
import { CATEGORY_META, reasonColor, STATE_META } from "../components/state";
import { duration, time } from "../lib/format";
import type { TimelineResponse } from "../lib/types";
import { Legend, TooltipBox } from "./common";

/** Vardiya molası: yarı saydam tarama, alttaki durum rengi görünmeye devam eder. */
/** Plan dışı (makinenin vardiyası yok): durum renkleri soluklaşır; buradaki duruş kayıp sayılmaz. */
const OFF_PLAN = "color-mix(in oklab, var(--surface) 65%, transparent)";

const BREAK_HATCH = `repeating-linear-gradient(135deg, color-mix(in oklab, ${CATEGORY_META.planned.color} 85%, transparent) 0 1.5px, transparent 1.5px 4px)`;

export const ganttLegend = (
  <Legend
    items={[
      { color: STATE_META.running.color, label: STATE_META.running.label, shape: "square" },
      { color: STATE_META.stopped.color, label: STATE_META.stopped.label, shape: "square" },
      { color: STATE_META.offline.color, label: STATE_META.offline.label, shape: "square" },
      { color: CATEGORY_META.planned.color, label: "Planlı duruş", shape: "square" },
      { color: BREAK_HATCH, label: "Mola (vardiya tanımı)", shape: "square" },
      { color: `linear-gradient(${OFF_PLAN}, ${OFF_PLAN}), ${STATE_META.stopped.color}`, label: "Plan dışı (kayıp sayılmaz)", shape: "square" },
    ]}
  />
);

export function Gantt({ data, onDowntimeClick }: { data: TimelineResponse; onDowntimeClick?: (id: number) => void }) {
  const [tip, setTip] = useState<{ x: number; y: number; flip: boolean; rows: { color?: string; label: string; value: React.ReactNode }[]; title: string } | null>(null);
  const start = new Date(data.window.from).getTime();
  const end = Math.min(new Date(data.window.to).getTime(), Date.now());
  const span = Math.max(1, end - start);
  const pos = (iso: string) => ((new Date(iso).getTime() - start) / span) * 100;
  const width = (a: string, b: string) => Math.max(0.15, pos(b) - pos(a));

  // Zaman ekseni: yaklaşık 6–8 etiket
  const stepH = Math.max(1, Math.round(span / 3_600_000 / 7));
  const ticks: number[] = [];
  const first = Math.ceil(start / (stepH * 3_600_000)) * stepH * 3_600_000;
  for (let t = first; t <= end; t += stepH * 3_600_000) ticks.push(t);

  // Kendi rengi olan nedenler lejantta adıyla gösterilir (kategori renkleri sabit lejantta)
  const colored = [...new Map(data.machines.flatMap((m) => m.downtimes).filter((d) => d.color).map((d) => [d.reason, d])).values()];

  const show = (e: React.MouseEvent, title: string, rows: { color?: string; label: string; value: React.ReactNode }[]) => {
    const host = (e.currentTarget as HTMLElement).closest("[data-gantt]") as HTMLElement;
    const r = host.getBoundingClientRect();
    // Sağ yarıda ipucu imlecin soluna açılır (kartın dışına taşmasın)
    setTip({ x: e.clientX - r.left, y: e.clientY - r.top, flip: e.clientX - r.left > r.width / 2, title, rows });
  };

  // Mola katmanı fareyi engellemez; ipucu, imlecin altındaki zamandan durum ve molayı birlikte bulur.
  /** Pencere içinde makinenin planı dışında kalan aralıklar (plan aralıkları sıralı gelir). */
  const offPlan = (plan: { from: string; to: string }[]) => {
    const out: { from: number; to: number }[] = [];
    let cursor = start;
    for (const p of plan) {
      const a = new Date(p.from).getTime();
      if (a > cursor) out.push({ from: cursor, to: Math.min(a, end) });
      cursor = Math.max(cursor, new Date(p.to).getTime());
    }
    if (cursor < end) out.push({ from: cursor, to: end });
    return out.filter((x) => x.to > x.from);
  };

  const showBand = (e: React.MouseEvent<HTMLDivElement>, m: TimelineResponse["machines"][number]) => {
    const r = e.currentTarget.getBoundingClientRect();
    const t = start + ((e.clientX - r.left) / r.width) * span;
    const at = (from: string, to: string) => new Date(from).getTime() <= t && t < new Date(to).getTime();
    const s = m.segments.find((x) => at(x.from, x.to));
    const b = m.breaks.find((x) => at(x.from, x.to));
    const planned = m.plan.some((x) => at(x.from, x.to));
    if (!s && !b) return setTip(null);
    const rows: { color?: string; label: string; value: React.ReactNode }[] = s
      ? [
          { label: "Başlangıç", value: time(s.from) },
          { label: "Bitiş", value: s.open ? "devam ediyor" : time(s.to) },
          { label: "Süre", value: duration((new Date(s.to).getTime() - new Date(s.from).getTime()) / 1000) },
        ]
      : [];
    if (b) rows.push({ color: CATEGORY_META.planned.color, label: "Mola", value: `${b.name} ${time(b.from)}–${time(b.to)}` });
    if (!planned) rows.push({ label: "Plan dışı", value: "kayıp sayılmaz" });
    show(e, s ? STATE_META[s.state].label : `Mola: ${b!.name}`, rows);
  };

  return (
    <div className="relative px-3" data-gantt onMouseLeave={() => setTip(null)}>
      <div className="grid gap-y-3" style={{ gridTemplateColumns: "110px 1fr" }}>
        {data.machines.map((m) => (
          <div key={m.machine_id} className="contents">
            <div className="truncate pt-1 pr-2 text-[12px] text-ink-2">{m.code}</div>
            <div className="relative">
              <div className="relative h-6 overflow-hidden rounded bg-surface-2" onMouseMove={(e) => showBand(e, m)}>
                {m.segments.map((s) => (
                  <div
                    key={s.from}
                    className="absolute inset-y-0.5 rounded-[2px]"
                    style={{ left: `calc(${pos(s.from)}% + 1px)`, width: `max(1px, calc(${width(s.from, s.to)}% - 2px))`, background: STATE_META[s.state].color }}
                  />
                ))}
                {/* Plan dışı zaman: durumların üstünde soluk örtü, fareyi engellemez */}
                {offPlan(m.plan).map((o) => (
                  <div key={o.from} className="pointer-events-none absolute inset-y-0" style={{ left: `${((o.from - start) / span) * 100}%`, width: `${((o.to - o.from) / span) * 100}%`, background: OFF_PLAN }} />
                ))}
                {/* Vardiya molaları durumların üstünde: taralı, fareyi engellemez */}
                {m.breaks.map((b) => (
                  <div
                    key={b.from}
                    className="pointer-events-none absolute inset-y-0 border-x"
                    style={{ left: `${pos(b.from)}%`, width: `${width(b.from, b.to)}%`, background: BREAK_HATCH, borderColor: CATEGORY_META.planned.color }}
                  />
                ))}
              </div>
              {/* Duruş kayıtları: ince şerit, kategori rengi; tıklanınca neden atama */}
              <div className="relative mt-0.5 h-2.5">
                {m.downtimes.map((d) => (
                  <button
                    key={d.id}
                    className="absolute inset-y-0 rounded-full"
                    style={{
                      left: `${pos(d.from)}%`,
                      width: `max(4px, ${width(d.from, d.to)}%)`,
                      background: reasonColor(d.category, d.color),
                      // Tamamen plan dışındaki duruş kayıp değildir: soluk
                      opacity: m.plan.some((p) => p.from < d.to && d.from < p.to) ? 1 : 0.35,
                    }}
                    onClick={() => onDowntimeClick?.(d.id)}
                    onMouseMove={(e) =>
                      show(e, d.reason ?? "Nedeni girilmedi", [
                        { color: reasonColor(d.category, d.color), label: CATEGORY_META[d.category].label, value: "" },
                        { label: "Zaman", value: `${time(d.from)}–${d.open ? "…" : time(d.to)}` },
                        { label: "Süre", value: duration((new Date(d.to).getTime() - new Date(d.from).getTime()) / 1000) },
                        ...(d.note ? [{ label: "Not", value: <span className="block max-w-60 whitespace-normal text-right font-normal">{d.note}</span> }] : []),
                      ])
                    }
                    aria-label={`Duruş ${time(d.from)}: ${d.reason ?? "nedeni girilmedi"}`}
                  />
                ))}
              </div>
            </div>
          </div>
        ))}
        <div />
        <div className="relative h-5 border-t border-line">
          {ticks.map((t) => (
            <span key={t} className="tabular absolute top-1 -translate-x-1/2 text-[11px] text-muted" style={{ left: `${((t - start) / span) * 100}%` }}>
              {time(new Date(t).toISOString())}
            </span>
          ))}
        </div>
      </div>
      {colored.length > 0 && (
        <div className="mt-2 pl-[110px]">
          <Legend items={colored.map((d) => ({ color: reasonColor(d.category, d.color), label: d.reason ?? "", shape: "square" as const }))} />
        </div>
      )}
      {tip && (
        <div className="pointer-events-none absolute z-10" style={{ left: tip.flip ? tip.x - 12 : tip.x + 12, top: tip.y + 12, transform: tip.flip ? "translateX(-100%)" : undefined }}>
          <TooltipBox title={tip.title} rows={tip.rows} />
        </div>
      )}
    </div>
  );
}
