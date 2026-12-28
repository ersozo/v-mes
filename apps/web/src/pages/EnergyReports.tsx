// Enerji raporları: tüketim, demand ve reaktif oranlar; fabrika toplamı veya tek analizör.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowDownRight, ArrowLeft, ArrowUpRight, CircleCheck, Download, Minus, OctagonAlert, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import {
  ConsumptionReport, consumptionReportLegend, demandLegend, DemandReport, EnergyHeatmap, EnergyHeatmapTable, EnergySeriesTable, reactiveLegend, ReactiveReport, type ConsumptionUnit,
} from "../charts/EnergyReport";
import { ChartCard } from "../components/ChartCard";
import { StatTile } from "../components/figures";
import { SitePicker, useSiteParam } from "../components/SitePicker";
import { Badge, Button, Card, Checkbox, Empty, ErrorBox, Input, PageHeader, Segmented, Select, Table } from "../components/ui";
import { api, download } from "../lib/api";
import { change, fixed, groupsFor, limitState, meterTree, priceNote, type EnergyGroup, type EnergyMeter, type EnergyReport } from "../lib/energy";
import { addDays, dateTime, dayText, localInputToIso, num, pct, todayLocal } from "../lib/format";
import { useSetUrlParams, useUrlState } from "../lib/url-state";
import { lira } from "../lib/utilities";

const PRESETS = [
  { value: "today", label: "Bugün", days: 1 }, { value: "yesterday", label: "Dün", days: 1 }, { value: "last_7_days", label: "Son 7 gün", days: 7 },
  { value: "this_month", label: "Bu ay", days: 31 }, { value: "last_month", label: "Geçen ay", days: 31 }, { value: "this_year", label: "Bu yıl", days: 366 },
  { value: "custom", label: "Özel", days: 0 },
] as const;
type Preset = (typeof PRESETS)[number]["value"];
const GROUP_LABEL: Record<EnergyGroup, string> = { quarter: "15 dk", hour: "Saat", day: "Gün", month: "Ay" };
const GROUP_TEXT: Record<EnergyGroup, string> = { quarter: "15 dakikalık", hour: "Saatlik", day: "Günlük", month: "Aylık" };

export function EnergyReportsPage() {
  const [site, , sites] = useSiteParam();
  const [presetRaw] = useUrlState<Preset>("preset", "this_month");
  const [meter, setMeter] = useUrlState("meter", "");
  const [groupRaw, setGroup] = useUrlState<string>("group", "");
  const [compare, setCompare] = useUrlState("compare", "1");
  const [unit, setUnit] = useUrlState<ConsumptionUnit>("birim", "kwh");
  const today = todayLocal();
  const [from] = useUrlState("from", addDays(today, -6));
  const [to] = useUrlState("to", today);
  const setParams = useSetUrlParams();

  const def = PRESETS.find((p) => p.value === presetRaw) ?? PRESETS[3];
  const preset = def.value;
  const days = preset === "custom" ? Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000) + 1 : def.days;
  const validRange = days >= 1 && days <= 400 && from <= today;
  const groups = groupsFor(days);
  const group = groups.includes(groupRaw as EnergyGroup) ? (groupRaw as EnergyGroup) : groups[0]!;
  const withPrev = compare === "1";

  const query = new URLSearchParams({ group_by: group });
  if (site) query.set("site_id", String(site.id));
  if (meter) query.set("meter_id", meter);
  if (preset === "custom") {
    if (validRange) { query.set("from", localInputToIso(`${from}T00:00`)); query.set("to", localInputToIso(`${addDays(to, 1)}T00:00`)); }
  } else query.set("preset", preset);
  const path = `/api/energy/report?${query}`;

  const meters = useQuery({ queryKey: ["energy-meters", site?.id], queryFn: () => api<EnergyMeter[]>(`/api/energy/meters?site_id=${site!.id}`), enabled: !!site });
  const q = useQuery({ queryKey: ["energy-report", path], queryFn: () => api<EnergyReport>(path), enabled: !!site && validRange, refetchInterval: 60_000, placeholderData: keepPreviousData });
  const r = validRange ? q.data : undefined;
  const s = r?.summary;
  const card = { loading: q.isFetching && (!r || q.isPlaceholderData), error: q.error, empty: !!r && !r.series.some((x) => x.kwh > 0) };
  const prevText = r ? `${dateTime(r.previous.from)} – ${dateTime(r.previous.to)}` : "";
  // Energy Suite analizörleri tek bir toplam reaktif enerji verir (endüktif sütununda); kapasitif ayrılamaz
  const suite = (meters.data ?? []).filter((m) => m.layout === "energy_suite");
  const suiteInTotal = suite.filter((m) => (meter ? String(m.id) === meter : r?.meters.some((x) => x.id === m.id && x.in_total)));
  const setRange = (f: string, t: string) => setParams({ from: f, to: t, group: null });

  return (
    <div className="mx-auto max-w-[1400px]">
      <Link to="/energy" className="mb-3 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink"><ArrowLeft className="size-4" /> Enerji</Link>
      <PageHeader title="Enerji raporları" subtitle={meter ? "Seçilen analizör" : "Fabrika toplamı: üst sayacı olmayan aktif analizörler"}
        actions={<Button icon={<Download className="size-4" />} disabled={!r} onClick={() => void download(`${path}&format=csv`, "enerji-tuketim.csv")}>Excel için indir (CSV)</Button>} />

      <div className="sticky top-0 z-10 -mx-4 mb-5 border-b border-line bg-page/95 px-4 py-3 backdrop-blur md:-mx-6 md:px-6 lg:-mx-8 lg:px-8">
        <div className="flex flex-wrap items-center gap-3">
          <SitePicker value={site} onChange={(id) => setParams({ site: String(id), meter: null })} sites={sites} />
          <Select aria-label="Analizör" className="w-auto min-w-48" value={meter} onChange={(e) => setMeter(e.target.value)}>
            <option value="">Fabrika toplamı</option>
            {meterTree(meters.data ?? []).map(({ meter: m, depth }) => <option key={m.id} value={m.id}>{"  ".repeat(depth)}{m.name}{m.is_active ? "" : " (pasif)"}</option>)}
          </Select>
          <div className="max-w-full overflow-x-auto [&_button]:shrink-0 [&_button]:whitespace-nowrap">
            <Segmented label="Zaman aralığı" value={preset} options={PRESETS.map(({ value, label }) => ({ value, label }))}
              onChange={(v) => setParams({ preset: v === "this_month" ? null : v, group: null })} />
          </div>
          {preset === "custom" && (
            <div className="flex items-center gap-2">
              <Input type="date" aria-label="Başlangıç" className="w-auto" value={from} max={today} onChange={(e) => e.target.value && setRange(e.target.value, to)} />
              <span className="text-muted">–</span>
              <Input type="date" aria-label="Bitiş" className="w-auto" value={to} onChange={(e) => e.target.value && setRange(from, e.target.value)} />
            </div>
          )}
          <Segmented label="Dönem" value={group} onChange={setGroup} options={(["quarter", "hour", "day", "month"] as const).filter((g) => groups.includes(g)).map((g) => ({ value: g, label: GROUP_LABEL[g] }))} />
          <Checkbox label="Önceki dönemle karşılaştır" checked={withPrev} onChange={(e) => setCompare(e.target.checked ? "1" : "0")} />
        </div>
      </div>

      {!validRange ? <ErrorBox error={`${dayText(from)} – ${dayText(to)} geçerli bir aralık değil. Bitiş başlangıçtan önce olamaz; en fazla 400 gün seçilebilir.`} /> : q.error && !r ? <ErrorBox error={q.error} onRetry={() => void q.refetch()} /> : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <StatTile label="Tüketim" value={s ? `${num(s.kwh, s.kwh >= 10_000 ? 0 : 1)} kWh` : "—"} sub={s && (withPrev ? <Change now={s.kwh} prev={s.prev_kwh} text={`${num(s.prev_kwh)} kWh`} complete={s.prev_complete} title={prevText} /> : s.gap_kwh > 0 ? `${num(s.gap_kwh, 1)} kWh kesinti sonrası` : undefined)} />
            <StatTile label="Elektrik maliyeti" value={lira(s?.cost)} sub={r && s && <span className="flex flex-col gap-0.5">
              {withPrev && s.cost !== null && s.unpriced_kwh === 0 && s.prev_cost !== null && <Change now={s.cost} prev={s.prev_cost} text={lira(s.prev_cost)} complete={s.prev_complete} title={prevText} />}
              <Link to={site ? `/energy/prices?site=${site.id}` : "/energy/prices"} className="hover:text-accent hover:underline">{priceNote(r.prices)}</Link>
            </span>} />
            <StatTile label="En yüksek demand" value={s?.max_demand_kw != null ? `${num(s.max_demand_kw, 1)} kW` : "—"}
              sub={s?.max_demand_ts && <Limit value={s.max_demand_kw} limit={s.demand_limit_kw} text={`${dateTime(s.max_demand_ts)}${s.demand_limit_kw ? ` · sözleşme ${num(s.demand_limit_kw)} kW` : ""}`} />} />
            <StatTile label="Endüktif oran" value={pct(s?.inductive_ratio)} sub={r && <Limit value={s?.inductive_ratio} limit={r.limits.inductive} text={`Sınır ${pct(r.limits.inductive, 0)}`} />} />
            <StatTile label="Kapasitif oran" value={pct(s?.capacitive_ratio)} sub={r && <Limit value={s?.capacitive_ratio} limit={r.limits.capacitive} text={`Sınır ${pct(r.limits.capacitive, 0)}`} />} />
          </div>
          {suiteInTotal.length > 0 && (
            <p role="note" className="mt-3 flex items-start gap-2 text-[13px] text-ink-2">
              <TriangleAlert className="mt-0.5 size-4 shrink-0 text-[var(--status-warning)]" aria-hidden />
              <span>{suiteInTotal.map((m) => m.name).join(", ")}: yalnızca toplam reaktif enerji ölçülüyor ve tamamı endüktif sayılıyor. Reaktif oranları ceza takibi için kullanmayın.</span>
            </p>
          )}

          <div className="mt-4 space-y-4">
            <ChartCard id="energy-report-consumption" title="Tüketim" subtitle={`${GROUP_TEXT[group]}, ${unit === "cost" ? "₺" : "kWh"}`} {...card} legend={consumptionReportLegend(r, withPrev)}
              actions={<Segmented size="sm" label="Tüketim birimi" value={unit === "cost" ? "cost" : "kwh"} onChange={setUnit} options={[{ value: "kwh", label: "kWh" }, { value: "cost", label: "Maliyet (₺)" }]} />}
              table={() => r && <EnergySeriesTable r={r} compare={withPrev} />}>
              {() => r && (unit === "cost" && s?.cost == null ? <Empty title="Bu aralık için elektrik birim fiyatı girilmemiş"><Link to="/energy/prices" className="font-medium text-accent hover:underline">Birim fiyat girin</Link></Empty> : <ConsumptionReport r={r} compare={withPrev} unit={unit} />)}
            </ChartCard>
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <ChartCard id="energy-report-demand" title="Demand" subtitle="Dönemin en yüksek 15 dakikalık ortalama gücü, kW" {...card} legend={demandLegend(r)} table={() => r && <EnergySeriesTable r={r} compare={withPrev} />}>
                {() => r && <DemandReport r={r} />}
              </ChartCard>
              <ChartCard id="energy-report-reactive" title="Reaktif oran" subtitle="Reaktif / aktif enerji. Ceza, fatura dönemi toplamına göre hesaplanır." {...card} legend={reactiveLegend(r)} table={() => r && <EnergySeriesTable r={r} compare={withPrev} />}>
                {() => r && <ReactiveReport r={r} />}
              </ChartCard>
            </div>
            {r?.heatmap && (
              <ChartCard id="energy-report-heatmap" title="Günün saatlerine göre tüketim" subtitle="kWh; kesinti sonrası tüketim dahil değildir" {...card} table={() => r.heatmap && <EnergyHeatmapTable days={r.heatmap} />}>
                {() => r.heatmap && <EnergyHeatmap days={r.heatmap} />}
              </ChartCard>
            )}
            {r && r.meters.length > 0 && <MeterBreakdown r={r} suiteIds={new Set(suite.map((m) => m.id))} withPrev={withPrev} csv={`${path}&format=csv&part=meters`} selected={meter} onSelect={(id) => setMeter(String(id))} />}
          </div>
        </>
      )}
    </div>
  );
}

/** Tüketim artışı kendiliğinden iyi veya kötü değildir (üretim artmış olabilir); bu yüzden renksiz. */
function Change({ now, prev, text, complete, title }: { now: number; prev: number | null; text: string; complete: boolean; title?: string }) {
  const d = change(now, prev);
  if (d === null) return <span title={title}>Önceki dönemde veri yok</span>;
  if (!complete) return <span title={title}>Önceki dönemin verisi eksik; karşılaştırılmadı</span>;
  const Icon = Math.abs(d) < 0.0005 ? Minus : d > 0 ? ArrowUpRight : ArrowDownRight;
  return <span title={title} className="inline-flex items-center gap-1"><Icon className="size-3.5" aria-hidden />{pct(Math.abs(d))} {d > 0 ? "artış" : d < 0 ? "azalış" : ""} · önceki {text}</span>;
}

function Limit({ value, limit, text }: { value: number | null | undefined; limit: number | null | undefined; text: string }) {
  const state = limitState(value, limit);
  const badge: ReactNode = state === "over" ? <Badge tone="critical"><OctagonAlert className="size-3.5" aria-hidden />Sınır aşıldı</Badge>
    : state === "near" ? <Badge tone="warning"><TriangleAlert className="size-3.5" aria-hidden />Sınıra yakın</Badge>
    : state === "ok" ? <Badge tone="good"><CircleCheck className="size-3.5" aria-hidden />Uygun</Badge> : null;
  return <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">{badge}<span>{text}</span></span>;
}

function MeterBreakdown({ r, suiteIds, withPrev, csv, selected, onSelect }: { r: EnergyReport; suiteIds: Set<number>; withPrev: boolean; csv: string; selected: string; onSelect: (id: number) => void }) {
  const total = r.meters.filter((m) => m.in_total).reduce((a, m) => a + m.kwh, 0);
  const cell = (value: number | null, limit: number | null, text: string) => {
    const over = limitState(value, limit) === "over";
    return <span className="inline-flex items-center justify-end gap-1">{over && <OctagonAlert className="size-3.5 text-[var(--status-critical)]" aria-label="Sınır aşıldı" />}{text}</span>;
  };
  return (
    <Card>
      <div className="flex items-start justify-between gap-2 px-4 pt-4 pb-2">
        <div><h3 className="font-semibold">Analizörler</h3><p className="text-[12px] text-muted">Pay, fabrika toplamına göredir. Raporu tek analizöre indirmek için adına tıklayın.</p></div>
        <Button size="sm" icon={<Download className="size-4" />} onClick={() => void download(csv, "enerji-analizorler.csv")}>CSV</Button>
      </div>
      <Table>
        <thead>
          <tr><th>Analizör</th><th className="text-right">Tüketim (kWh)</th><th className="text-right">Maliyet</th><th className="text-right">Pay</th>{withPrev && <th className="text-right">Değişim</th>}
            <th className="text-right">En yüksek demand (kW)</th><th>Demand zamanı</th><th className="text-right">Endüktif</th><th className="text-right">Kapasitif</th><th className="text-right" title="Bağlı makinenin toplam üretimine göre">kWh/adet</th></tr>
        </thead>
        <tbody className="tabular">
          {meterTree(r.meters).map(({ meter: m, depth }) => {
            const d = m.prev_complete ? change(m.kwh, m.prev_kwh) : null;
            return (
              <tr key={m.id} className={String(m.id) === selected ? "bg-surface-2" : ""}>
                <td style={{ paddingLeft: 12 + depth * 20 }}><button className="text-left font-medium hover:text-accent hover:underline" onClick={() => onSelect(m.id)}>{m.name}</button>{!m.is_active && <span className="ml-2 text-muted">pasif</span>}</td>
                <td className="text-right font-medium">{num(m.kwh, 1)}</td>
                <td className="text-right">{lira(m.cost)}</td>
                <td className="text-right">{total > 0 ? pct(m.kwh / total) : "—"}</td>
                {withPrev && <td className="text-right">{d === null ? "—" : `${d > 0 ? "+" : d < 0 ? "−" : ""}${pct(Math.abs(d))}`}</td>}
                <td className="text-right">{cell(m.max_demand_kw, m.demand_limit_kw, fixed(m.max_demand_kw, 1))}</td>
                <td className="whitespace-nowrap text-ink-2">{dateTime(m.max_demand_ts)}</td>
                <td className="text-right">{cell(m.inductive_ratio, r.limits.inductive, pct(m.inductive_ratio))}</td>
                <td className="text-right">{suiteIds.has(m.id) ? <span title="Bu analizörde ayrı ölçülmüyor">—</span> : cell(m.capacitive_ratio, r.limits.capacitive, pct(m.capacitive_ratio))}</td>
                <td className="text-right" title={m.production_count ? `${num(m.production_count)} adet` : undefined}>{m.kwh_per_piece === null ? "—" : fixed(m.kwh_per_piece, m.kwh_per_piece < 1 ? 4 : 2)}</td>
              </tr>
            );
          })}
        </tbody>
      </Table>
    </Card>
  );
}
