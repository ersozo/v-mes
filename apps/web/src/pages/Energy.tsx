// Enerji: analizör listesi, durumları ve bugünkü tüketim.
import { useQuery } from "@tanstack/react-query";
import { ChartColumn, Plus, ReceiptText, Zap } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { EnergyMeterDialog } from "../components/EnergyMeterDialog";
import { StatTile } from "../components/figures";
import { MeterBadge } from "../components/MeterBadge";
import { LinkButton } from "../components/LinkButton";
import { SitePicker, useSiteParam } from "../components/SitePicker";
import { Button, Card, Empty, ErrorBox, Input, PageHeader, Segmented, Spinner, Table } from "../components/ui";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { fixed, kilo, powerFactor, topLevel, type EnergyConsumption, type EnergyMeter } from "../lib/energy";
import { dateTime, num } from "../lib/format";
import { useUrlState } from "../lib/url-state";

const problem = (m: EnergyMeter) => m.state !== "ok" && m.state !== "off" && m.state !== "inactive";

export function EnergyPage() {
  const { user } = useAuth();
  const configure = can(user, "configure");
  const [site, setSite, sites] = useSiteParam();
  const [filter, setFilter] = useUrlState<"all" | "problem">("durum", "all");
  const [search, setSearch] = useState("");
  const [edit, setEdit] = useState<EnergyMeter | "new" | null>(null);
  const meters = useQuery({ queryKey: ["energy-meters", site?.id], queryFn: () => api<EnergyMeter[]>(`/api/energy/meters?site_id=${site!.id}`), enabled: !!site, refetchInterval: 5_000 });
  const today = useQuery({ queryKey: ["energy-consumption", site?.id], queryFn: () => api<EnergyConsumption>(`/api/energy/consumption?preset=today&site_id=${site!.id}`), enabled: !!site, refetchInterval: 30_000 });

  const all = meters.data ?? [];
  const kwh = new Map((today.data?.meters ?? []).map((x) => [x.meter_id, x]));
  const top = topLevel(all);
  const live = top.filter((m) => m.state === "ok");
  const problems = all.filter(problem);
  const off = all.filter((m) => m.state === "off").length;
  const q = search.trim().toLocaleLowerCase("tr");
  const rows = all.filter((m) => (filter === "all" || problem(m)) && (!q || [m.name, m.code, m.machine_code ?? "", m.host].some((x) => x.toLocaleLowerCase("tr").includes(q))));
  const waiting = all.some((m) => m.state === "no_data");

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="Enerji" subtitle="Enerji analizörlerinin durumu, anlık yükü ve bugünkü tüketimi"
        actions={<><SitePicker value={site} onChange={setSite} sites={sites} /><LinkButton to={site ? `/energy/reports?site=${site.id}` : "/energy/reports"} icon={<ChartColumn className="size-4" />}>Raporlar</LinkButton><LinkButton to={site ? `/energy/prices?site=${site.id}` : "/energy/prices"} icon={<ReceiptText className="size-4" />}>Birim fiyatlar</LinkButton>{configure && <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEdit("new")}>Analizör ekle</Button>}</>} />
      {meters.error ? <ErrorBox error={meters.error} onRetry={() => void meters.refetch()} /> : !meters.data ? <Spinner /> : !all.length ? (
        <Card><Empty title="Henüz analizör tanımlanmamış" icon={<Zap className="size-8" />}>Analizörü PLC okur ve DB_Energy bloğuna yazar; burada PLC adresini ve DB numarasını tanımlarsınız.</Empty></Card>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <StatTile label="Anlık toplam güç" value={live.length ? `${fixed(live.reduce((s, m) => s + (m.values?.p_total ?? 0), 0) / 1000, 1)} kW` : "—"}
              sub={live.length === top.length ? "Üst sayacı olmayan analizörlerin toplamı" : `${top.length} ana analizörden ${live.length} tanesinin toplamı`} />
            <StatTile label="Bugünkü tüketim" value={today.data ? `${num(top.reduce((s, m) => s + (kwh.get(m.id)?.kwh ?? 0), 0), 1)} kWh` : "—"} sub="Üst sayacı olmayan analizörlerin toplamı" />
            <StatTile label="Çalışan analizör" value={`${all.filter((m) => m.state === "ok").length} / ${all.filter((m) => m.is_active).length}`} sub={problems.length ? `${problems.length} analizörde sorun var` : off ? `${off} analizör kapalı` : "Hepsinden veri geliyor"} />
          </div>
          {waiting && configure && (
            <p className="mt-3 text-[13px] text-ink-2">Bazı analizörlerden henüz veri gelmedi. Yeni tanımladıysanız <Link to="/configurator" className="font-medium text-accent hover:underline">PLC konfigüratöründen akışı dağıtın</Link>.</p>
          )}
          <Card className="mt-4">
            <div className="flex flex-wrap items-center justify-between gap-2 p-3">
              <Segmented label="Durum süzgeci" value={filter} onChange={setFilter} options={[{ value: "all", label: `Tümü (${all.length})` }, { value: "problem", label: `Sorunlu (${problems.length})` }]} />
              <Input className="w-64" type="search" aria-label="Analizör ara" placeholder="Ad, kod, makine veya IP ara" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            {!rows.length ? <Empty title={q ? "Aramayla eşleşen analizör yok" : "Sorunlu analizör yok"} /> : (
              <Table>
                <thead>
                  <tr><th>Analizör</th><th>Durum</th><th>Makine</th><th className="text-right">Güç (kW)</th><th className="text-right">Güç faktörü</th><th className="text-right">Bugün (kWh)</th><th className="text-right">Endeks (kWh)</th><th>Son ölçüm</th>{configure && <th />}</tr>
                </thead>
                <tbody className="tabular">
                  {rows.map((m) => {
                    const v = m.state === "ok" ? m.values : null;   // eski ölçüm anlık değer gibi gösterilmez
                    const index = m.values?.e_active_import;
                    return (
                      <tr key={m.id} className={m.is_active ? "" : "opacity-60"}>
                        <td><Link to={`/energy/${m.id}`} className="font-medium text-ink hover:text-accent hover:underline">{m.name}</Link><div className="font-mono text-[12px] text-muted">{m.code}</div></td>
                        <td><MeterBadge state={m.state} /></td>
                        <td className="text-ink-2">{m.machine_code ?? "—"}</td>
                        <td className="text-right font-medium">{fixed(kilo(v?.p_total), 1)}</td>
                        <td className="text-right">{fixed(powerFactor(v?.p_total, v?.s_total), 2)}</td>
                        <td className="text-right">{today.data ? fixed(kwh.get(m.id)?.kwh ?? 0, 1) : "—"}</td>
                        <td className="text-right">{index === undefined ? "—" : num(index / 100)}</td>
                        <td className="whitespace-nowrap text-ink-2">{dateTime(m.last_update_ts)}</td>
                        {configure && <td className="text-right"><Button size="sm" onClick={() => setEdit(m)} aria-label={`${m.name} düzenle`}>Düzenle</Button></td>}
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            )}
          </Card>
        </>
      )}
      {configure && <EnergyMeterDialog meter={edit} site={site} meters={all} onClose={() => setEdit(null)} />}
    </div>
  );
}
