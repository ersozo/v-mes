import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Cpu, Tag as TagIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { AssignDowntimeDialog, PlcBadge, PlcFaultText } from "../components/AssignDowntime";
import { ChartCard } from "../components/ChartCard";
import { OeeTiles } from "../components/figures";
import { CategoryTag, reasonColor, StateBadge } from "../components/state";
import { Button, Card, ErrorBox, PageHeader, Segmented, Spinner, Table } from "../components/ui";
import { Gantt, ganttLegend } from "../charts/Gantt";
import { STATIONS_TYPES, StationsChart, StationsTable, type StationsType } from "../charts/Stations";
import { TELEMETRY_TYPES, TelemetryChart, type TelemetryPoint, type TelemetryType } from "../charts/Telemetry";
import { type TimeRange, useTimeZoom, ZoomReset } from "../charts/zoom";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { dateTime, duration, num, since, time } from "../lib/format";
import { useDebounced, useNow } from "../lib/hooks";
import { liveCycle } from "../lib/cycle";
import { useLive } from "../lib/live";
import type { Downtime, LiveOee, MachineDetail, StationsResponse, TelemetryResponse, TimelineResponse, UnmappedFaultCode } from "../lib/types";

export function MachineDetailPage() {
  const id = Number(useParams().id);
  const { user } = useAuth();
  const now = useNow(1000);
  const [assign, setAssign] = useState<Downtime | null>(null);
  // Ortak zaman penceresi: durum geçmişinde veya bir sensör grafiğinde seçilen pencere hepsine uygulanır
  const [view, setView] = useState<TimeRange | null>(null);
  const machine = useQuery({ queryKey: ["machine", id], queryFn: () => api<MachineDetail>(`/api/machines/${id}`) });
  const live = useLive((s) => s.machines[id], id);
  const downtimeVersion = useLive((s) => s.downtimeVersion);
  const oee = useQuery({ queryKey: ["oee-live", "machine", id], queryFn: () => api<LiveOee>(`/api/oee/live?scope=machine&id=${id}`), refetchInterval: 30_000 });
  const timeline = useQuery({
    queryKey: ["timeline", "machine", id, downtimeVersion],
    queryFn: () => api<TimelineResponse>(`/api/reports/state-timeline?scope=machine&id=${id}&preset=today`),
    refetchInterval: 60_000,
  });
  const downtimes = useQuery({
    queryKey: ["downtimes", id, downtimeVersion],
    queryFn: () => api<Downtime[]>(`/api/downtimes?machine_id=${id}&limit=20`),
  });

  if (machine.isLoading) return <Spinner />;
  if (machine.error) return <ErrorBox error={machine.error} />;
  const m = machine.data!;
  // İstasyon sinyalleri tek tek grafik yerine "İstasyonlar" kartında birlikte gösterilir
  const processTags = (m.plc?.tags ?? []).filter((t) => t.role === "process" && t.station == null);
  const hasStations = (m.plc?.tags ?? []).some((t) => t.station != null);
  // Ayrı grafiği olan process tag'i yoksa İstasyonlar kartı canlı değerlerin yanındaki boş alana yerleşir
  const stationsBeside = hasStations && processTags.length === 0;
  const cycle = liveCycle(live?.counts, now);

  return (
    <div className="mx-auto max-w-[1400px]">
      <Link to="/" className="mb-3 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink">
        <ArrowLeft className="size-4" /> Canlı panel
      </Link>
      <PageHeader
        title={m.name}
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-2">
            <span className="text-muted">{m.code}</span>
            <StateBadge state={live?.state} />
            {live?.since && <span>{duration(since(live.since, now))} süredir</span>}
            {cycle && <span>· çevrim {num(cycle.cycleSeconds, 1)} sn · {num(cycle.perMinute, 1)} adet/dk</span>}
          </span>
        }
      />

      <div className="mb-1 text-[13px] text-muted">{oee.data ? `${oee.data.window.label} (${time(oee.data.window.from)}–${time(oee.data.window.to)})` : "Vardiya"}</div>
      <OeeTiles m={oee.data?.summary} />

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="p-4">
          <h3 className="mb-3 flex items-center gap-2 font-semibold">
            <TagIcon className="size-4 text-muted" /> Canlı değerler
          </h3>
          <dl className="divide-y divide-line">
            {/* Alarm word'leri telemetri olarak gelmez (aktif bitler duruş nedenine çevrilir) */}
            {(m.plc?.tags ?? []).filter((t) => t.role !== "alarm_bits").map((t) => {
              const v = live?.tags[t.name];
              return (
                <div key={t.name} className="flex items-baseline justify-between gap-3 py-1.5">
                  <dt className="text-ink-2">
                    {t.name} <span className="text-[11px] text-muted">{t.address}</span>
                  </dt>
                  <dd className="tabular font-medium">
                    {v === undefined ? "—" : t.role === "running" ? (v ? "evet" : "hayır") : num(v, t.role === "process" ? 1 : 0)}
                    {t.unit && v !== undefined && t.role !== "running" ? <span className="ml-1 text-[12px] font-normal text-muted">{t.unit}</span> : null}
                  </dd>
                </div>
              );
            })}
          </dl>
          <p className="mt-2 text-[12px] text-muted">Son okuma: {live?.tags_ts ? time(live.tags_ts) + ":" + new Date(live.tags_ts).getSeconds().toString().padStart(2, "0") : "—"}</p>
        </Card>

        <div className="space-y-4 lg:col-span-2">
          {stationsBeside && <StationsCard machineId={id} pollMs={m.plc?.poll_ms ?? 1000} className="h-full" />}
          {processTags.map((t, i) => (
            <ProcessTagChart
              key={t.name}
              machineId={id}
              tag={t.name}
              unit={t.unit}
              colorIndex={i}
              liveValue={live?.tags[t.name]}
              liveTs={live?.tags_ts ?? null}
              view={view}
              onViewChange={setView}
              dayFrom={timeline.data ? new Date(timeline.data.window.from).getTime() : null}
            />
          ))}
        </div>
      </div>

      <div className="mt-4">
        <ChartCard id="m-timeline" title="Bugünkü durum geçmişi" loading={timeline.isFetching} error={timeline.error} empty={!timeline.data?.machines.length} legend={ganttLegend}>
          {() =>
            timeline.data && (
              <Gantt data={timeline.data} view={view} onViewChange={setView} onDowntimeClick={(dtId) => can(user, "operate") && setAssign(downtimes.data?.find((d) => d.id === dtId) ?? null)} />
            )
          }
        </ChartCard>
      </div>

      {hasStations && !stationsBeside && <StationsCard machineId={id} pollMs={m.plc?.poll_ms ?? 1000} className="mt-4" />}

      <Card className="mt-4 p-4">
        <h3 className="mb-2 font-semibold">Son duruşlar</h3>
        <Table>
          <thead>
            <tr>
              <th>Başlangıç</th>
              <th className="text-right">Süre</th>
              <th>Neden</th>
              <th>Not</th>
              <th />
            </tr>
          </thead>
          <tbody className="tabular">
            {(downtimes.data ?? []).map((d) => (
              <tr key={d.id}>
                <td>{dateTime(d.start_ts)}</td>
                <td className="text-right">{d.open ? <span className="font-medium">{duration(since(d.start_ts, now))} · devam ediyor</span> : duration(d.duration_seconds)}</td>
                <td>
                  {d.reason_name ? (
                    <span className="inline-flex items-center gap-2 font-medium">
                      {d.reason_color && <span className="inline-block size-2.5 rounded-sm" style={{ background: reasonColor(d.category, d.reason_color) }} aria-hidden />}
                      {d.reason_name}
                      <PlcBadge downtime={d} />
                    </span>
                  ) : d.off_plan ? (
                    <span className="text-[12px] text-muted" title="Makinenin vardiyası dışında; OEE'ye ve Pareto'ya girmez">Plan dışı</span>
                  ) : <CategoryTag category="unassigned" />}
                  {d.plc_fault_code !== null && <div className="mt-0.5"><PlcFaultText downtime={d} className="text-[12px]" /></div>}
                </td>
                <td className="text-ink-2">{d.note ?? ""}</td>
                <td className="text-right">
                  {can(user, "operate") && (
                    <Button size="sm" variant={d.reason_id || d.off_plan ? "ghost" : "secondary"} onClick={() => setAssign(d)}>
                      {d.reason_id ? "Değiştir" : "Neden gir"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>

      {(m.plc?.tags ?? []).some((t) => t.role === "fault_code" || t.role === "alarm_bits") && (
        <UnmappedCodesCard machineId={id} canConfigure={can(user, "configure")} version={downtimeVersion} />
      )}

      <AssignDowntimeDialog downtime={assign} onClose={() => setAssign(null)} />
    </div>
  );
}

/** Duruşlarda görülen ama bir nedene bağlı olmayan PLC kodları: kod listesinde eşlenirse sonraki duruşlar otomatik dolar. */
function UnmappedCodesCard({ machineId, canConfigure, version }: { machineId: number; canConfigure: boolean; version: number }) {
  const q = useQuery({
    queryKey: ["fault-codes-unmapped", machineId, version],
    queryFn: () => api<UnmappedFaultCode[]>(`/api/machines/${machineId}/fault-codes/unmapped?days=30`),
  });
  const rows = q.data ?? [];
  if (!rows.length) return null;
  return (
    <Card className="mt-4 p-4">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="flex items-center gap-2 font-semibold"><Cpu className="size-4 text-muted" aria-hidden />Eşlenmemiş PLC kodları</h3>
        {canConfigure && (
          <Link to={`/configurator?sel=machine:${machineId}`} className="text-[13px] font-medium text-accent hover:underline">Kod listesinde eşle →</Link>
        )}
      </div>
      <p className="mb-2 text-[13px] text-ink-2">Son 30 günde duruşa yol açan, bir duruş nedenine bağlı olmayan kodlar. Eşlenince sonraki duruşların nedeni otomatik dolar.</p>
      <Table>
        <thead>
          <tr><th>Kod</th><th>Metin</th><th className="text-right">Duruş</th><th className="text-right">Toplam süre</th><th className="text-right">Nedeni boş</th><th>Son</th></tr>
        </thead>
        <tbody className="tabular">
          {rows.map((r) => (
            <tr key={r.code}>
              <td className="font-mono">{r.code}</td>
              <td>{r.plc_text ?? <span className="text-muted">{r.listed ? "—" : "listede yok"}</span>}</td>
              <td className="text-right">{num(r.downtimes)}</td>
              <td className="text-right">{duration(r.total_seconds)}</td>
              <td className="text-right">{num(r.unassigned)}</td>
              <td>{dateTime(r.last_ts)}</td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  );
}

const STATION_PRESETS = [
  { value: "current_shift", label: "Vardiya" },
  { value: "today", label: "Bugün" },
  { value: "last_24h", label: "Son 24 saat" },
  { value: "last_7_days", label: "Son 7 gün" },
] as const;
type StationPreset = (typeof STATION_PRESETS)[number]["value"];

/** Seri istasyonlu makinede istasyon başına çalışma oranı (darboğaz analizi). */
function StationsCard({ machineId, pollMs, className }: { machineId: number; pollMs: number; className?: string }) {
  const [preset, setPreset] = useState<StationPreset>("today");
  const stations = useQuery({
    queryKey: ["stations", machineId, preset],
    queryFn: () => api<StationsResponse>(`/api/reports/stations?machine_id=${machineId}&preset=${preset}`),
    refetchInterval: 60_000,
  });
  const w = stations.data?.window;
  return (
    <ChartCard<StationsType>
      id="m-stations"
      className={className}
      actions={<Segmented size="sm" label="İstasyon analizi dönemi" value={preset} onChange={setPreset} options={[...STATION_PRESETS]} />}
      title="İstasyonlar"
      subtitle={w ? `Darboğaz analizi · ${w.label} (${dateTime(w.from)}–${time(w.to)})` : "Darboğaz analizi"}
      types={STATIONS_TYPES}
      defaultType="bar"
      loading={stations.isLoading}
      error={stations.error}
      empty={!stations.data?.stations.some((s) => s.samples > 0)}
      table={() => stations.data && <StationsTable data={stations.data} pollMs={pollMs} />}
    >
      {(t) => stations.data && <StationsChart data={stations.data} type={t} pollMs={pollMs} />}
    </ChartCard>
  );
}

/** Canlı sensör grafiğinin yeniden çizim aralığı (1 saatlik grafikte ~1 piksel). */
const LIVE_REDRAW_MS = 5_000;

/**
 * Son 1 saatin geçmişi + canlı değerler. Ortak pencere seçiliyse (bugünün içinde herhangi bir aralık) o aralığın
 * ayrıntılı verisi ayrıca çekilir ve kaba verinin o aralıktaki kısmının yerine geçer; pencere canlıyı takip etmez.
 */
function ProcessTagChart({
  machineId,
  tag,
  unit,
  colorIndex,
  liveValue,
  liveTs,
  view,
  onViewChange,
  dayFrom,
}: {
  machineId: number;
  tag: string;
  unit?: string | null;
  colorIndex: number;
  liveValue?: number;
  liveTs: string | null;
  view: TimeRange | null;
  onViewChange: (v: TimeRange | null) => void;
  /** Durum geçmişinin başlangıcı: yakınlaştırma/kaydırma buraya kadar gidebilir. */
  dayFrom: number | null;
}) {
  const history = useQuery({
    queryKey: ["telemetry", machineId, tag],
    queryFn: () => {
      const q = new URLSearchParams({
        machine_id: String(machineId),
        tags: tag,
        from: new Date(Date.now() - 3_600_000).toISOString(),
        to: new Date().toISOString(),
        max_points: "720",
      });
      return api<TelemetryResponse>(`/api/telemetry?${q}`);
    },
    staleTime: Infinity,
  });

  // Seçilen pencerenin ayrıntılı verisi (tekerlekle yakınlaştırırken her adımda değil, durunca çekilir).
  // Kenarlardan biraz taşırılır ki çizgi kenara kadar uzansın.
  const fetchView = useDebounced(view, 300);
  const detail = useQuery({
    queryKey: ["telemetry", machineId, tag, fetchView?.from, fetchView?.to],
    enabled: fetchView !== null,
    queryFn: () => {
      const pad = (fetchView!.to - fetchView!.from) * 0.02;
      const q = new URLSearchParams({
        machine_id: String(machineId),
        tags: tag,
        from: new Date(fetchView!.from - pad).toISOString(),
        to: new Date(Math.min(Date.now(), fetchView!.to + pad)).toISOString(),
        max_points: "720",
      });
      return api<TelemetryResponse>(`/api/telemetry?${q}`);
    },
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });

  // Canlı noktalar her okumada biriktirilir ama grafik ~1 piksellik zaman adımında bir yeniden çizilir:
  // 1 saatlik grafikte piksel başına ~5 sn düşer, her saniye çizmek görünmez ama tam çizim maliyeti öder.
  // Eksen de bu çizim anına sabitlenir (her yeniden işlemede kayan eksen grafiği baştan kurdururdu).
  const liveRef = useRef<TelemetryPoint[]>([]);
  const [drawnAt, setDrawnAt] = useState(() => Date.now());
  useEffect(() => {
    if (liveValue === undefined || !liveTs) return;
    const t = new Date(liveTs).getTime();
    const arr = liveRef.current;
    if (arr.length && arr[arr.length - 1]!.t >= t) return;
    arr.push({ t, avg: liveValue, min: liveValue, max: liveValue });
    const cutoff = Date.now() - 3_600_000;
    while (arr.length && arr[0]!.t < cutoff) arr.shift();
    if (Date.now() - drawnAt >= LIVE_REDRAW_MS) setDrawnAt(Date.now());
  }, [liveValue, liveTs, drawnAt]);

  const toPoints = (r: TelemetryResponse | undefined) => (r?.series[tag] ?? []).map((p) => ({ t: new Date(p.ts).getTime(), avg: p.avg, min: p.min, max: p.max }));
  const coarse = useMemo(() => {
    const hist = toPoints(history.data);
    const lastHist = hist.length ? hist[hist.length - 1]!.t : 0;
    return [...hist, ...liveRef.current.filter((p) => p.t > lastHist)];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [history.data, tag, drawnAt]);
  const points = useMemo(() => {
    if (!view || !detail.data) return coarse;
    // Ayrıntılı veri kendi aralığında kaba verinin yerine geçer; dışında (kaydırırken yeni veri gelene kadar) kaba veri
    const fine = toPoints(detail.data);
    if (!fine.length) return coarse;
    const a = fine[0]!.t;
    const b = fine[fine.length - 1]!.t;
    return [...coarse.filter((p) => p.t < a), ...fine, ...coarse.filter((p) => p.t > b)];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [coarse, detail.data, view !== null, tag]);

  const base = { from: drawnAt - 3_600_000, to: drawnAt };
  const zoom = useTimeZoom({ base, bounds: { from: Math.min(dayFrom ?? base.from, base.from), to: drawnAt }, view, onViewChange });
  const hhmm = (v: number) => time(new Date(v).toISOString());

  return (
    <ChartCard<TelemetryType>
      id={`tel-${tag}`}
      title={tag}
      subtitle={
        zoom.zoomed
          ? `${hhmm(zoom.start)}–${hhmm(zoom.end)}${unit ? ` · ${unit}` : ""} · canlı duraklatıldı${detail.isFetching ? " · yükleniyor…" : ""}`
          : `Son 1 saat${unit ? ` · ${unit}` : ""} · canlı · yakınlaştırmak için sürükleyin`
      }
      types={TELEMETRY_TYPES}
      defaultType="line"
      loading={history.isLoading}
      error={history.error ?? detail.error}
      empty={points.length === 0}
      actions={zoom.zoomed ? <ZoomReset zoom={zoom} /> : undefined}
    >
      {(t) => <TelemetryChart points={points} type={t} unit={unit} colorIndex={colorIndex} zoom={zoom} />}
    </ChartCard>
  );
}
