import { useQuery } from "@tanstack/react-query";
import { Gauge, SlidersHorizontal, Timer } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Meter, StatTile } from "../components/figures";
import { ScopeDialog } from "../components/ScopeTree";
import { useSites } from "../components/SitePicker";
import { STATE_META, StateBadge } from "../components/state";
import { Button, Card, cn, Empty, ErrorBox, PageHeader, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { buildScopeTree, describeScope, resolveScope, useDashboardScope } from "../lib/dashboard-scope";
import { clock, duration, num, pct, since, time } from "../lib/format";
import { useNow } from "../lib/hooks";
import { liveCycle } from "../lib/cycle";
import { useLive, type LiveMachine } from "../lib/live";
import type { HierarchyArea, LiveOee, Machine, ProductionOrder } from "../lib/types";

export function LiveDashboard() {
  const hierarchy = useQuery({ queryKey: ["hierarchy"], queryFn: () => api<HierarchyArea[]>("/api/hierarchy") });
  const sites = useSites().data ?? [];
  // Kullanıcının panelde görmek istediği birimler (boş = hepsi); özet kutular da yalnızca bunlardan hesaplanır
  const [scope, setScope] = useDashboardScope();
  const [editing, setEditing] = useState(false);
  const tree = buildScopeTree(hierarchy.data ?? [], sites);
  const visible = hierarchy.data ? resolveScope(tree, scope) : null;
  const machinesParam = visible ? [...visible].sort((a, b) => a - b).join(",") : "";
  const live = useQuery({
    queryKey: ["oee-live", machinesParam],
    queryFn: () => api<LiveOee>(`/api/oee/live${machinesParam ? `?machines=${machinesParam}` : ""}`),
    // Seçim varsa hiyerarşi çözülmeden (ya da hiç makine kalmamışsa) tüm fabrikanın özeti istenmez
    enabled: scope.length === 0 || (visible !== null && visible.size > 0),
    refetchInterval: 30_000,
  });
  const orders = useQuery({
    queryKey: ["orders", "running"],
    queryFn: () => api<ProductionOrder[]>("/api/production-orders?status=running"),
    refetchInterval: 30_000,
  });
  const machinesLive = useLive((s) => s.machines);

  if (hierarchy.isLoading) return <Spinner />;
  if (hierarchy.error) return <ErrorBox error={hierarchy.error} onRetry={() => hierarchy.refetch()} />;

  const shown = (m: Machine) => m.is_active && (!visible || visible.has(m.id));
  const defined = (hierarchy.data ?? []).flatMap((a) => a.lines.flatMap((l) => l.machines)).filter((m) => m.is_active);
  const all = defined.filter(shown);
  const scopeNames = describeScope(tree, scope);
  const counts = { running: 0, stopped: 0, offline: 0 };
  for (const m of all) {
    const st = machinesLive[m.id]?.state;
    if (st) counts[st]++;
    else counts.offline++;
  }
  const oeeById = new Map(live.data?.machines.map((m) => [m.machine_id, m]));
  const orderByMachine = new Map(orders.data?.map((o) => [o.machine_id, o]));
  const w = live.data?.window;
  const windowText = (x: NonNullable<typeof w>) => `${x.label} · ${time(x.from)}–${time(x.to)}`;
  // Birden çok fabrikada her fabrika kendi vardiyasıyla hesaplanır
  const siteWindows = new Map((live.data?.sites ?? []).map((x) => [x.site_id, x.window]));
  const multiSite = sites.length > 1;

  const machineGrid = (machines: Machine[]) => (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
      {machines.map((m) => (
        <MachineCard key={m.id} machine={m} live={machinesLive[m.id]} oee={oeeById.get(m.id)} order={orderByMachine.get(m.id)} />
      ))}
    </div>
  );
  const areaSection = (area: HierarchyArea) => {
    const solo = area.lines.filter((l) => l.is_standalone).flatMap((l) => l.machines.filter(shown));
    if (!solo.length && !area.lines.some((l) => !l.is_standalone && l.machines.some(shown))) return null;
    return (
      <section key={area.id} className="mb-8">
        <h2 className="mb-3 text-[13px] font-semibold tracking-wide text-muted uppercase">{area.name}</h2>
        {area.lines.filter((l) => !l.is_standalone).map((line) => {
          const machines = line.machines.filter(shown);
          if (!machines.length) return null;
          return (
            <div key={line.id} className="mb-5">
              <h3 className="mb-2 font-medium text-ink-2">{line.name}</h3>
              {machineGrid(machines)}
            </div>
          );
        })}
        {/* Tekil makineler hat başlığı olmadan */}
        {solo.length > 0 && <div className="mb-5">{machineGrid(solo)}</div>}
      </section>
    );
  };

  return (
    <div className="mx-auto max-w-[1600px]">
      <PageHeader title="Canlı panel"
        subtitle={!w ? "Vardiya bilgisi yükleniyor" : multiSite ? (live.data?.sites ?? []).map((x) => `${x.site_name}: ${windowText(x.window)}`).join("  ·  ") : windowText(w)}
        actions={defined.length > 0 && (
          <Button size="sm" icon={<SlidersHorizontal className="size-4" />} onClick={() => setEditing(true)}>Paneli düzenle</Button>
        )} />

      {scope.length > 0 && (
        <div className="-mt-2 mb-4 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-line bg-surface-2 px-3 py-2 text-[13px]" role="status">
          <span className="text-ink-2">Görünüm:</span>
          <span className="font-medium">{scopeNames.length ? scopeNames.join(", ") : "—"}</span>
          <span className="text-muted">· {all.length}/{defined.length} makine</span>
          <button type="button" className="ml-auto font-medium text-accent hover:underline" onClick={() => setScope([])}>Tümünü göster</button>
        </div>
      )}
      <ScopeDialog open={editing} onClose={() => setEditing(false)} tree={tree} value={scope} onApply={setScope} />

      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatTile className="col-span-2" hero label="Vardiya OEE" value={pct(live.data?.summary.oee)} meter={live.data?.summary.oee ?? null}
          sub={
            live.data && !live.data.summary.on_plan
              ? "Bu vardiyada planlı üretim yok"
              : live.data && live.data.summary.oee === null && live.data.summary.unattributed_count > 0
                ? `${num(live.data.summary.unattributed_count)} adet iş emri olmadan üretildi; performans ve OEE hesaplanamıyor`
                : `${num(live.data?.summary.total_count)} adet · ${all.length} makine${scope.length ? " (seçili)" : ""}`
          } />
        {(["running", "stopped", "offline"] as const).map((s) => (
          <StatTile
            key={s}
            label={STATE_META[s].label}
            value={
              <span className="inline-flex items-center gap-2">
                <span className="state-dot inline-flex [&_svg]:size-5" style={{ color: STATE_META[s].color }}>
                  {STATE_META[s].icon}
                </span>
                {counts[s]}
              </span>
            }
            sub="makine"
          />
        ))}
      </div>

      {defined.length > 0 && all.length === 0 ? (
        <Card>
          <Empty title="Seçtiğiniz birimlerde etkin makine yok" icon={<Gauge className="size-8" />}>
            Birimler kaldırılmış ya da makineleri devre dışı bırakılmış olabilir.{" "}
            <button type="button" className="font-medium text-accent hover:underline" onClick={() => setScope([])}>Tümünü göster</button>
          </Empty>
        </Card>
      ) : all.length === 0 ? (
        <Card>
          <Empty title="Henüz makine tanımlanmamış" icon={<Gauge className="size-8" />}>
            PLC konfigüratöründen alan, hat ve makine ekleyin.
          </Empty>
        </Card>
      ) : (
        multiSite
          ? sites.map((site) => {
              const areas = (hierarchy.data ?? []).filter((a) => a.site_id === site.id);
              const sw = siteWindows.get(site.id);
              if (!areas.some((a) => a.lines.some((l) => l.machines.some(shown)))) return null;
              return (
                <div key={site.id} className="mb-10">
                  <h2 className="mb-4 flex flex-wrap items-baseline gap-x-3 border-b border-line pb-2 text-lg font-semibold">
                    {site.name}
                    {sw && <span className="text-[13px] font-normal text-ink-2">{windowText(sw)}</span>}
                  </h2>
                  {areas.map(areaSection)}
                </div>
              );
            })
          : (hierarchy.data ?? []).map(areaSection)
      )}
    </div>
  );
}

function MachineCard({ machine, live, oee, order }: { machine: Machine; live: LiveMachine | undefined; oee: LiveOee["machines"][number] | undefined; order?: ProductionOrder }) {
  const now = useNow(1000);
  const state = live?.state ?? null;
  const cycle = liveCycle(live?.counts, now);
  const ideal = order?.ideal_cycle_seconds ?? null;
  // Ölçülen çevrim idealden %10'dan fazla uzunsa (yavaşlama) değer turuncu
  const slowBy = cycle && ideal ? cycle.cycleSeconds / ideal - 1 : null;
  const slow = slowBy !== null && slowBy > 0.1;
  const downtimeFor = live?.downtime_start ? since(live.downtime_start, now) : null;

  return (
    <Link to={`/machines/${machine.id}`} className="group block rounded-xl focus-visible:outline-offset-4">
      <Card className="relative overflow-hidden p-4 transition-colors group-hover:bg-surface-2">
        {/* Durum şeridi: renk + rozet (ikon ve etiket) birlikte */}
        <div className="absolute inset-y-0 left-0 w-1" style={{ background: STATE_META[state ?? "unknown"].color }} aria-hidden />
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="truncate font-semibold">{machine.name}</div>
            <div className="text-[12px] text-muted">{machine.code}</div>
          </div>
          <StateBadge state={state} />
        </div>

        <div className="mt-1 text-[12px] text-ink-2">{live?.since ? `${duration(since(live.since, now))} süredir` : "Durum bekleniyor"}</div>

        <div className="mt-4 grid grid-cols-2 gap-3">
          <div>
            <div className="text-[12px] text-muted">Vardiya OEE</div>
            <div className="text-xl font-semibold">{pct(oee?.oee)}</div>
            <Meter value={oee?.oee} label={`${machine.name} vardiya OEE`} />
            {oee && !oee.on_plan && <div className="mt-1 text-[11px] text-muted">Bu vardiyada planlı üretim yok</div>}
            {oee && oee.unattributed_count > 0 && (
              <div className="mt-1 text-[11px] text-muted"
                title={oee.oee === null
                  ? "Bu vardiyada iş emri olmadan üretim yapıldı; ideal hız bilinmediği için performans hesaplanamıyor."
                  : "Bu vardiyada iş emri olmadan üretim yapıldı; o dilim performans hesabına katılmadı."}>
                İş emirsiz üretim var
              </div>
            )}
          </div>
          <div>
            {/* Yöneticiler bu makineleri çevrim süresiyle değerlendirir: çevrim öne, hız altta */}
            <div className="text-[12px] text-muted">Çevrim süresi</div>
            <div className="text-xl font-semibold" title={slow ? `İdeal çevrimden %${num(slowBy! * 100)} yavaş` : undefined}>
              {cycle === null ? <span className="text-[13px] font-normal text-muted">{state === "running" ? "ölçülüyor…" : "—"}</span>
                : <><span className={cn(slow && "text-[var(--status-serious)]")}>{num(cycle.cycleSeconds, 1)}</span> <span className="text-[12px] font-normal text-muted">sn</span></>}
            </div>
            {(cycle || ideal) && (
              <div className="mt-1 text-[11px] text-muted tabular">
                {ideal && <>ideal {num(ideal, 1)} sn</>}
                {/* Renk tek işaret olmasın: yavaşlama oranı metin olarak da */}
                {slow && <span className="text-[var(--status-serious)]"> (+%{num(slowBy! * 100)})</span>}
                {cycle && ideal && " · "}
                {cycle && <>{num(cycle.perMinute, 1)} adet/dk</>}
              </div>
            )}
          </div>
        </div>

        {downtimeFor !== null && (
          <div className="mt-3 flex items-center gap-2 rounded-lg bg-surface-2 px-2.5 py-1.5 text-[13px]">
            <Timer className="size-4 text-[var(--state-stopped)]" aria-hidden />
            <span className="tabular font-medium">{clock(downtimeFor)}</span>
            <span className="text-ink-2">duruş</span>
          </div>
        )}

        <div className="mt-3 border-t border-line pt-3 text-[13px]">
          {order ? (
            <>
              <div className="flex justify-between gap-2">
                <span className="truncate text-ink-2">
                  {order.order_no} · {order.product_name}
                </span>
                <span className="tabular shrink-0 font-medium">
                  {num(order.good_qty)} / {num(order.target_qty)}
                </span>
              </div>
              <div className="mt-1.5">
                <Meter value={order.progress} tone="accent" label="İş emri ilerlemesi" />
              </div>
            </>
          ) : (
            <span className="text-muted">Çalışan iş emri yok</span>
          )}
        </div>
      </Card>
    </Link>
  );
}
