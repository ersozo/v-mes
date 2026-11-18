// Vardiya planı: hat × gün takvimi. Hücreler sürüklenerek (veya Shift+tıklanarak) seçilir, seçime çalışma düzeni atanır.
// Plan kaydı olmayan günlerde hat fabrikanın bütün vardiyalarında çalışır. Plan günü vardiyanın başladığı gündür.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarRange, ChevronLeft, ChevronRight } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { SitePicker, useSiteParam } from "../components/SitePicker";
import { Button, Card, Checkbox, cn, Empty, ErrorBox, Field, Input, PageHeader, Select, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { addDays, dayText, todayLocal } from "../lib/format";
import type { HierarchyArea, LinePlan, Shift, WorkPattern } from "../lib/types";
import { useUrlState } from "../lib/url-state";

const WEEKDAY = ["Pt", "Sa", "Ça", "Pe", "Cu", "Ct", "Pz"];
const NO_PRODUCTION = "repeating-linear-gradient(135deg, color-mix(in oklab, var(--muted) 55%, transparent) 0 1.5px, transparent 1.5px 5px)";

interface Row {
  lineId: number;
  label: string;
  sub: string;
  area: string;
}

interface Cell {
  row: number;
  col: number;
}

function monthDays(month: string): string[] {
  const first = `${month}-01`;
  const days: string[] = [];
  for (let d = first; d.startsWith(month); d = addDays(d, 1)) days.push(d);
  return days;
}

function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const t = new Date(Date.UTC(y, m - 1 + n, 1));
  return t.toISOString().slice(0, 7);
}

const monthName = (month: string) =>
  new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${month}-01T00:00:00Z`));

/** Pazartesi = 0 */
const weekday = (d: string) => (new Date(d + "T00:00:00Z").getUTCDay() + 6) % 7;

export function PlanningPage() {
  const { user } = useAuth();
  const editable = can(user, "configure");
  const [site, setSite, sites] = useSiteParam();
  const today = todayLocal();
  const [month, setMonth] = useUrlState("month", today.slice(0, 7));
  const days = useMemo(() => monthDays(month), [month]);
  const from = days[0]!;
  const to = days[days.length - 1]!;

  const hierarchy = useQuery({ queryKey: ["hierarchy"], queryFn: () => api<HierarchyArea[]>("/api/hierarchy") });
  const patterns = useQuery({ queryKey: ["work-patterns", site?.id], queryFn: () => api<WorkPattern[]>(`/api/work-patterns?site_id=${site!.id}`), enabled: !!site });
  const shifts = useQuery({ queryKey: ["shifts", site?.id], queryFn: () => api<Shift[]>(`/api/shifts?site_id=${site!.id}`), enabled: !!site });
  const plans = useQuery({
    queryKey: ["line-plans", site?.id, from, to],
    queryFn: () => api<LinePlan[]>(`/api/line-plans?site_id=${site!.id}&from=${from}&to=${to}`),
    enabled: !!site,
  });

  const rows: Row[] = useMemo(
    () =>
      (hierarchy.data ?? [])
        .filter((a) => a.site_id === site?.id)
        .flatMap((a) =>
          a.lines.map((l) => {
            const m = l.machines[0];
            return l.is_standalone
              ? { lineId: l.id, label: m ? m.name : l.name, sub: m ? `${m.code} · tekil makine` : "tekil makine", area: a.name }
              : { lineId: l.id, label: l.name, sub: `${l.machines.length} makine`, area: a.name };
          }),
        ),
    [hierarchy.data, site?.id],
  );

  const patternById = new Map((patterns.data ?? []).map((p) => [p.id, p]));
  const colorOf = useMemo(() => {
    const filled = (patterns.data ?? []).filter((p) => p.shift_ids.length > 0);
    return (p: WorkPattern) => (p.shift_ids.length === 0 ? null : `var(--series-${(filled.indexOf(p) % 8) + 1})`);
  }, [patterns.data]);
  const plansByLine = useMemo(() => {
    const m = new Map<number, LinePlan[]>();
    for (const p of plans.data ?? []) m.set(p.line_id, [...(m.get(p.line_id) ?? []), p]);
    return m;
  }, [plans.data]);
  const planOn = (lineId: number, d: string) => plansByLine.get(lineId)?.find((p) => p.start_date <= d && (p.end_date === null || d <= p.end_date));

  // --- Seçim (sürükle, Shift+tıkla) ---
  const [anchor, setAnchor] = useState<Cell | null>(null);
  const [focus, setFocus] = useState<Cell | null>(null);
  const dragging = useRef(false);
  useEffect(() => {
    const up = () => (dragging.current = false);
    window.addEventListener("pointerup", up);
    return () => window.removeEventListener("pointerup", up);
  }, []);
  useEffect(() => {
    setAnchor(null);
    setFocus(null);
  }, [month, site?.id]);
  const cellAt = (x: number, y: number): Cell | null => {
    const el = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-cell]");
    if (!el) return null;
    const [row, col] = el.dataset.cell!.split(":").map(Number) as [number, number];
    return { row, col };
  };
  const sel = anchor && focus
    ? { r0: Math.min(anchor.row, focus.row), r1: Math.max(anchor.row, focus.row), c0: Math.min(anchor.col, focus.col), c1: Math.max(anchor.col, focus.col) }
    : null;
  const selected = (row: number, col: number) => !!sel && row >= sel.r0 && row <= sel.r1 && col >= sel.c0 && col <= sel.c1;

  const onPointerDown = (e: React.PointerEvent) => {
    if (!editable || e.button !== 0) return;
    const c = cellAt(e.clientX, e.clientY);
    if (!c) return;
    e.preventDefault();
    if (e.shiftKey && anchor) setFocus(c);
    else {
      setAnchor(c);
      setFocus(c);
    }
    dragging.current = true;
  };
  const onPointerMove = (e: React.PointerEvent) => {
    if (!dragging.current) return;
    const c = cellAt(e.clientX, e.clientY);
    if (c && (c.row !== focus?.row || c.col !== focus?.col)) setFocus(c);
  };

  const loading = hierarchy.isLoading || patterns.isLoading || plans.isLoading || shifts.isLoading;
  const shiftName = new Map((shifts.data ?? []).map((s) => [s.id, s.name]));
  const describe = (p: WorkPattern) => (p.shift_ids.length ? p.shift_ids.map((id) => shiftName.get(id) ?? "?").join(" + ") : "üretim yok");

  return (
    <div className="mx-auto max-w-[1600px]">
      <PageHeader
        title="Vardiya planı"
        subtitle="Hatların hangi gün hangi çalışma düzeniyle üretim yapacağı. Plan girilmemiş günlerde hat bütün vardiyalarda çalışır."
        actions={
          <>
            <SitePicker value={site} onChange={setSite} sites={sites} />
            <div className="inline-flex items-center gap-1">
              <Button size="sm" variant="ghost" aria-label="Önceki ay" icon={<ChevronLeft className="size-4" />} onClick={() => setMonth(shiftMonth(month, -1))} />
              <span className="w-32 text-center font-medium capitalize">{monthName(month)}</span>
              <Button size="sm" variant="ghost" aria-label="Sonraki ay" icon={<ChevronRight className="size-4" />} onClick={() => setMonth(shiftMonth(month, 1))} />
              {month !== today.slice(0, 7) && <Button size="sm" onClick={() => setMonth(today.slice(0, 7))}>Bu ay</Button>}
            </div>
          </>
        }
      />

      {plans.error && <div className="mb-3"><ErrorBox error={plans.error} onRetry={() => plans.refetch()} /></div>}
      {loading ? <Spinner /> : rows.length === 0 ? (
        <Card><Empty title="Bu fabrikada hat yok" icon={<CalendarRange className="size-8" />}>PLC konfigüratöründen alan ve hat ekleyin.</Empty></Card>
      ) : (
        <>
          <Legend patterns={patterns.data ?? []} colorOf={colorOf} describe={describe} />
          <Card className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-[12px] select-none" onPointerDown={onPointerDown} onPointerMove={onPointerMove}>
              <thead>
                <tr>
                  <th className="sticky left-0 z-10 min-w-48 bg-surface px-3 py-2 text-left font-medium text-muted">Hat</th>
                  {days.map((d) => (
                    <th key={d} className={cn("min-w-7 px-0 py-1 text-center font-normal tabular", weekday(d) >= 5 ? "text-muted" : "text-ink-2", d === today && "text-accent font-semibold")}>
                      <div>{Number(d.slice(8))}</div>
                      <div className="text-[10px]">{WEEKDAY[weekday(d)]}</div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, ri) => (
                  <Fragment key={r.lineId}>
                    {(ri === 0 || rows[ri - 1]!.area !== r.area) && (
                      <tr>
                        <td colSpan={days.length + 1} className="sticky left-0 border-t border-line bg-surface-2 px-3 py-1 text-[11px] font-semibold tracking-wide text-muted uppercase">{r.area}</td>
                      </tr>
                    )}
                    <tr>
                      <td className="sticky left-0 z-10 border-t border-line bg-surface px-3 py-1.5">
                        <div className="font-medium">{r.label}</div>
                        <div className="text-[11px] text-muted">{r.sub}</div>
                      </td>
                      {days.map((d, ci) => {
                        const p = planOn(r.lineId, d);
                        const pat = p ? patternById.get(p.pattern_id) : undefined;
                        const color = pat ? colorOf(pat) : null;
                        const span = p ? (p.end_date ? `${dayText(p.start_date)}–${dayText(p.end_date)}` : `${dayText(p.start_date)} tarihinden itibaren`) : "";
                        return (
                          <td key={d} data-cell={`${ri}:${ci}`}
                            title={`${r.label} · ${dayText(d)} · ${pat ? `${pat.name} (${describe(pat)}) · ${span}${p?.created_by ? ` · ${p.created_by}` : ""}` : "Plan yok: bütün vardiyalar"}`}
                            className={cn("h-9 border-t border-l border-line p-0.5", editable && "cursor-cell touch-none", d === today && "bg-[color-mix(in_oklab,var(--accent)_8%,transparent)]")}>
                            <div className={cn("h-full w-full rounded-sm", selected(ri, ci) && "ring-2 ring-ink ring-offset-1 ring-offset-surface")}
                              style={pat ? (color ? { background: color } : { backgroundImage: NO_PRODUCTION }) : undefined} />
                          </td>
                        );
                      })}
                    </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
          </Card>
          {editable && sel && (
            <AssignPanel
              key={`${sel.r0}-${sel.r1}-${sel.c0}-${sel.c1}`}
              lines={rows.slice(sel.r0, sel.r1 + 1)}
              start={days[sel.c0]!}
              end={days[sel.c1]!}
              today={today}
              patterns={patterns.data ?? []}
              describe={describe}
              onDone={() => {
                setAnchor(null);
                setFocus(null);
              }}
            />
          )}
          {editable && !sel && (
            <p className="mt-3 text-[13px] text-muted">Planlamak için hücreleri sürükleyerek seçin (birden çok hat ve gün seçilebilir; Shift+tıklama seçimi genişletir).</p>
          )}
          {(patterns.data ?? []).length === 0 && (
            <p className="mt-3 text-[13px] text-ink-2">
              Henüz çalışma düzeni yok. <Link className="text-accent underline" to="/definitions?tab=shifts">Tanımlar → Vardiyalar</Link> sayfasından ekleyin.
            </p>
          )}
        </>
      )}
    </div>
  );
}

function Legend({ patterns, colorOf, describe }: { patterns: WorkPattern[]; colorOf: (p: WorkPattern) => string | null; describe: (p: WorkPattern) => string }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px] text-ink-2">
      <span className="inline-flex items-center gap-1.5">
        <span className="inline-block size-3 rounded-sm border border-line" aria-hidden /> Plan yok (bütün vardiyalar)
      </span>
      {patterns.map((p) => {
        const c = colorOf(p);
        return (
          <span key={p.id} className="inline-flex items-center gap-1.5" title={describe(p)}>
            <span className="inline-block size-3 rounded-sm" style={c ? { background: c } : { backgroundImage: NO_PRODUCTION }} aria-hidden />
            {p.name} <span className="text-muted">({describe(p)})</span>
          </span>
        );
      })}
    </div>
  );
}

function AssignPanel({ lines, start: initialStart, end: initialEnd, today, patterns, describe, onDone }: {
  lines: Row[]; start: string; end: string; today: string; patterns: WorkPattern[]; describe: (p: WorkPattern) => string; onDone: () => void;
}) {
  const qc = useQueryClient();
  const [patternId, setPatternId] = useState<string>(patterns[0] ? String(patterns[0].id) : "");
  const [start, setStart] = useState(initialStart);
  const [end, setEnd] = useState(initialEnd);
  const [openEnded, setOpenEnded] = useState(false);
  const apply = useMutation({
    mutationFn: () =>
      api("/api/line-plans/apply", {
        method: "POST",
        json: { line_ids: lines.map((l) => l.lineId), pattern_id: patternId === "none" ? null : Number(patternId), start_date: start, end_date: openEnded ? null : end },
      }),
    onSuccess: () => {
      void qc.invalidateQueries();
      onDone();
    },
  });
  const invalid = !patternId || !start || (!openEnded && (!end || end < start));
  return (
    <Card className="mt-3 p-4">
      <div className="mb-3 font-medium">
        {lines.length === 1 ? lines[0]!.label : `${lines.length} hat`} · {dayText(start)}{openEnded ? " tarihinden itibaren" : start === end ? "" : ` – ${dayText(end)}`}
      </div>
      {apply.error && <div className="mb-3"><ErrorBox error={apply.error} /></div>}
      <div className="flex flex-wrap items-end gap-4">
        <Field label="Çalışma düzeni">{(id) => (
          <Select id={id} className="w-auto min-w-56" value={patternId} onChange={(e) => setPatternId(e.target.value)}>
            {patterns.map((p) => <option key={p.id} value={p.id}>{p.name} ({describe(p)})</option>)}
            <option value="none">Planı kaldır (bütün vardiyalar)</option>
          </Select>
        )}</Field>
        <Field label="Başlangıç">{(id) => <Input id={id} type="date" className="w-40" value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
        <Field label="Bitiş">{(id) => <Input id={id} type="date" className="w-40" value={end} disabled={openEnded} onChange={(e) => setEnd(e.target.value)} />}</Field>
        <div className="pb-2"><Checkbox label="Süresiz (sonraki plan değişikliğine kadar)" checked={openEnded} onChange={(e) => setOpenEnded(e.target.checked)} /></div>
        <div className="ml-auto flex gap-2">
          <Button variant="ghost" onClick={onDone}>Vazgeç</Button>
          <Button variant="primary" loading={apply.isPending} disabled={invalid} onClick={() => apply.mutate()}>Uygula</Button>
        </div>
      </div>
      {lines.length > 1 && <p className="mt-2 text-[12px] text-muted">{lines.map((l) => l.label).join(", ")}</p>}
      {openEnded && <p className="mt-2 text-[13px] text-ink-2">Süresiz plan, başlangıçtan sonraki bütün planların yerine geçer.</p>}
      {start < today && <p className="mt-2 text-[13px] text-[var(--status-serious)]">Geçmiş günler değişecek; o günlerin raporları yeni plana göre yeniden hesaplanır.</p>}
    </Card>
  );
}
