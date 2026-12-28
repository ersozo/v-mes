// Tekil analizör: anlık değerler, güç kalitesi, eğriler ve tüketim.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChartColumn, PowerOff, Settings2, TriangleAlert } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ConsumptionBars, consumptionLegend, ConsumptionTable, EnergyLines, EnergyLinesTable, measureLegend, MEASURES, type EnergyMeasure } from "../charts/Energy";
import { ChartCard } from "../components/ChartCard";
import { EnergyMeterDialog } from "../components/EnergyMeterDialog";
import { StatTile } from "../components/figures";
import { LinkButton } from "../components/LinkButton";
import { METER_STATE, MeterBadge } from "../components/MeterBadge";
import { useSites } from "../components/SitePicker";
import { Button, Card, ErrorBox, PageHeader, Segmented, Spinner, Table } from "../components/ui";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { fixed, hexWord, kilo, powerFactor, unbalance, type EnergyHistory, type EnergyMeter } from "../lib/energy";
import { dateTime, num, pct } from "../lib/format";
import { useUrlState } from "../lib/url-state";

const PRESETS = [
  { value: "today", label: "Bugün" }, { value: "yesterday", label: "Dün" }, { value: "last_24h", label: "Son 24 saat" },
  { value: "last_7_days", label: "Son 7 gün" }, { value: "this_month", label: "Bu ay" },
] as const;
type Preset = (typeof PRESETS)[number]["value"];

/** Faz tablosunun satırları: alan öneki, etiket, bölen, ondalık, toplam alanı */
const PHASES: [prefix: string, suffix: string, label: string, div: number, digits: number, total?: string][] = [
  ["u_l", "n", "Gerilim (V)", 1, 1], ["i_l", "", "Akım (A)", 1, 1], ["p_l", "", "Aktif güç (kW)", 1000, 2, "p_total"], ["q_l", "", "Reaktif güç (kvar)", 1000, 2, "q_total"],
  ["s_l", "", "Görünür güç (kVA)", 1000, 2, "s_total"], ["thd_u_l", "", "Gerilim THD (%)", 1, 1], ["thd_i_l", "", "Akım THD (%)", 1, 1],
];

export function EnergyMeterPage() {
  const id = Number(useParams().id);
  const { user } = useAuth();
  const navigate = useNavigate();
  const configure = can(user, "configure");
  const sites = useSites().data ?? [];
  const [preset, setPreset] = useUrlState<Preset>("donem", "today");
  const [measure, setMeasure] = useUrlState<EnergyMeasure>("olcum", "power");
  const [edit, setEdit] = useState(false);
  const q = useQuery({ queryKey: ["energy-meters", "one", id], queryFn: () => api<EnergyMeter>(`/api/energy/meters/${id}`), refetchInterval: 5_000 });
  const siblings = useQuery({ queryKey: ["energy-meters", q.data?.site_id], queryFn: () => api<EnergyMeter[]>(`/api/energy/meters?site_id=${q.data!.site_id}`), enabled: !!q.data });
  const history = useQuery({ queryKey: ["energy-history", id, preset], queryFn: () => api<EnergyHistory>(`/api/energy/meters/${id}/history?preset=${preset}`), refetchInterval: 60_000, placeholderData: keepPreviousData });

  if (q.isLoading) return <Spinner />;
  if (!q.data) return <ErrorBox error={q.error} />;
  const m = q.data;
  const v = m.values ?? {};
  const ok = m.state === "ok";
  const has = m.values !== null;
  // Energy Suite yapısı tek bir toplam reaktif enerji verir; endüktif / kapasitif ayrılamaz
  const suite = m.layout === "energy_suite";
  const h = history.data;
  const parent = siblings.data?.find((x) => x.id === m.parent_id);
  const reactive = h && h.totals.kwh > 0 ? { ind: h.totals.inductive_kvarh / h.totals.kwh, cap: h.totals.capacitive_kvarh / h.totals.kwh } : null;
  const shown = MEASURES[measure] ? measure : "power";
  const energy = (x: number | undefined, unit: string) => (x === undefined ? "—" : `${num(x / 100, 1)} ${unit}`);
  const note = ok ? undefined : "Son bilinen değer";

  return (
    <div className="mx-auto max-w-[1400px]">
      <Link to={`/energy?site=${m.site_id}`} className="mb-3 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink"><ArrowLeft className="size-4" /> Enerji</Link>
      <PageHeader title={m.name}
        subtitle={<span className="inline-flex flex-wrap items-center gap-2"><span className="text-muted">{m.code}</span><MeterBadge state={m.state} /><span>Son ölçüm: {dateTime(m.last_update_ts)}</span></span>}
        actions={<><LinkButton to={`/energy/reports?site=${m.site_id}&meter=${m.id}`} icon={<ChartColumn className="size-4" />}>Rapor</LinkButton>{configure && <Button icon={<Settings2 className="size-4" />} onClick={() => setEdit(true)}>Düzenle</Button>}</>} />

      {!ok && (
        <div role={m.state === "off" ? "status" : "alert"} className="mb-4 flex items-start gap-3 rounded-lg border border-line bg-surface-2 p-3 text-ink-2">
          {m.state === "off" ? <PowerOff className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden /> : <TriangleAlert className="mt-0.5 size-4 shrink-0 text-[var(--status-serious)]" aria-hidden />}
          <span>
            {METER_STATE[m.state].help}
            {m.state === "comm_error" && !!m.error_code && <> {suite ? "Status" : "Modbus hata kodu"}: <span className="font-mono">{hexWord(m.error_code)}</span>.</>}
            {has && " Aşağıdaki anlık değerler son geçerli ölçümdür."}
          </span>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile label="Aktif güç" value={has ? `${fixed(kilo(v.p_total), 1)} kW` : "—"} sub={note} />
        <StatTile label="Güç faktörü" value={fixed(powerFactor(v.p_total, v.s_total), 2)} sub={note} />
        <StatTile label="Reaktif güç" value={has ? `${fixed(kilo(v.q_total), 1)} kvar` : "—"} sub={note} />
        <StatTile label="Endeks" value={v.e_active_import === undefined ? "—" : `${num(v.e_active_import / 100)} kWh`} sub="Analizörün tüketim sayacı" />
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="p-4 lg:col-span-2">
          <h3 className="mb-2 font-semibold">Faz değerleri</h3>
          <Table className={ok ? "" : "opacity-60"}>
            <thead><tr><th>Ölçüm</th><th className="text-right">L1</th><th className="text-right">L2</th><th className="text-right">L3</th><th className="text-right">Toplam</th></tr></thead>
            <tbody className="tabular">
              {PHASES.map(([prefix, suffix, label, div, digits, total]) => (
                <tr key={label}>
                  <td className="text-ink-2">{label}</td>
                  {[1, 2, 3].map((n) => { const x = v[`${prefix}${n}${suffix}`]; return <td key={n} className="text-right font-medium">{fixed(x === undefined ? null : x / div, digits)}</td>; })}
                  <td className="text-right font-medium">{total ? fixed(v[total] === undefined ? null : v[total] / div, digits) : ""}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
        <Card className="p-4">
          <h3 className="mb-2 font-semibold">Ayrıntılar</h3>
          <dl className="divide-y divide-line">
            <Detail label="Hat gerilimi (L12 / L23 / L31)" value={`${fixed(v.u_l12, 0)} / ${fixed(v.u_l23, 0)} / ${fixed(v.u_l31, 0)} V`} />
            <Detail label="Frekans" value={has ? `${fixed(v.frequency, 2)} Hz` : "—"} />
            <Detail label="Gerilim dengesizliği" value={pct(unbalance([v.u_l1n, v.u_l2n, v.u_l3n]))} />
            <Detail label="Akım dengesizliği" value={pct(unbalance([v.i_l1, v.i_l2, v.i_l3]))} />
            <Detail label="Üretim sayacı" value={num(v.production_count)} />
            <Detail label="Verilen enerji" value={energy(v.e_active_export, "kWh")} />
            <Detail label="Makine" value={m.machine_id ? <Link className="text-accent hover:underline" to={`/machines/${m.machine_id}`}>{m.machine_code}</Link> : "—"} />
            <Detail label="Üst sayaç" value={parent ? <Link className="text-accent hover:underline" to={`/energy/${parent.id}`}>{parent.name}</Link> : "—"} />
            <Detail label="Sözleşme gücü" value={m.demand_limit_kw ? `${num(m.demand_limit_kw)} kW` : "—"} />
            <Detail label="Model" value={m.model ?? "—"} />
            <Detail label="PLC" value={<span className="font-mono text-[12px]">{m.host} · DB{m.db_number} {suite || m.db_offset > 0 ? `@ ${m.db_offset}` : ""}{suite ? "" : ` [${m.meter_index}]`}</span>} />
            {suite && <Detail label="Status" value={<span className="font-mono">{m.error_code === null ? "—" : hexWord(m.error_code)}</span>} />}
          </dl>
        </Card>
      </div>

      <div className="mt-6 mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Geçmiş</h2>
        <Segmented label="Dönem" value={preset} onChange={setPreset} options={[...PRESETS]} />
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile label="Tüketim" value={h ? `${num(h.totals.kwh, 1)} kWh` : "—"} sub={h && h.totals.gap_kwh > 0 ? `${num(h.totals.gap_kwh, 1)} kWh kesinti sonrası` : undefined} />
        <StatTile label="En yüksek demand" value={h?.totals.max_demand_kw != null ? `${num(h.totals.max_demand_kw, 1)} kW` : "—"} sub="15 dakikalık ortalama güç" />
        <StatTile label={suite ? "Reaktif oran" : "Endüktif oran"} value={pct(reactive?.ind)} sub={suite ? "Toplam reaktif / aktif enerji" : "Reaktif (Q1) / aktif enerji"} />
        <StatTile label="Kapasitif oran" value={suite ? "—" : pct(reactive?.cap)} sub={suite ? "Bu analizörde ayrı ölçülmüyor" : "Reaktif (Q4) / aktif enerji"} />
      </div>
      <div className="mt-4 space-y-4">
        <ChartCard id="energy-lines" title={MEASURES[shown].label} subtitle={h && h.step_minutes > 1 ? `${h.step_minutes} dakikalık ortalamalar` : "Dakikalık ortalamalar"}
          loading={history.isFetching && !h} error={history.error} empty={!h?.samples.length} legend={measureLegend(shown)}
          actions={<Segmented size="sm" label="Ölçüm" value={shown} onChange={setMeasure} options={(Object.keys(MEASURES) as EnergyMeasure[]).map((k) => ({ value: k, label: MEASURES[k].label }))} />}
          table={() => h && <EnergyLinesTable data={h} measure={shown} />}>
          {() => h && <EnergyLines data={h} measure={shown} />}
        </ChartCard>
        <ChartCard id="energy-consumption" title="Tüketim" subtitle={h?.consumption_unit === "day" ? "Günlük, kWh" : "Saatlik, kWh"}
          loading={history.isFetching && !h} error={history.error} empty={!h?.consumption.length} legend={consumptionLegend(h)} table={() => h && <ConsumptionTable data={h} />}>
          {() => h && <ConsumptionBars data={h} />}
        </ChartCard>
      </div>
      {configure && <EnergyMeterDialog meter={edit ? m : null} site={sites.find((s) => s.id === m.site_id)} meters={siblings.data ?? []} onClose={() => setEdit(false)} onDeleted={() => navigate("/energy")} />}
    </div>
  );
}

function Detail({ label, value }: { label: string; value: ReactNode }) {
  return <div className="flex items-baseline justify-between gap-3 py-1.5"><dt className="text-ink-2">{label}</dt><dd className="tabular whitespace-nowrap text-right font-medium">{value}</dd></div>;
}
