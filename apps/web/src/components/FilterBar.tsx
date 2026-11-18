// Rapor filtre çubuğu: tüm kartları tek yerden kapsar (kart içinde filtre yok). Değerler URL'de.
import { useQuery } from "@tanstack/react-query";
import { CalendarRange } from "lucide-react";
import { useMemo } from "react";
import { api } from "../lib/api";
import { isoToLocalInput, localInputToIso } from "../lib/format";
import type { HierarchyArea } from "../lib/types";
import { useSetUrlParams, useUrlState } from "../lib/url-state";
import { useSites } from "./SitePicker";
import { Checkbox, Input, Segmented, Select } from "./ui";

export const PRESETS = [
  { value: "current_shift", label: "Bu vardiya" },
  { value: "today", label: "Bugün" },
  { value: "yesterday", label: "Dün" },
  { value: "last_7_days", label: "Son 7 gün" },
  { value: "this_month", label: "Bu ay" },
  { value: "custom", label: "Özel" },
] as const;

export type GroupBy = "hour" | "shift" | "day" | "week";

export interface ReportFilters {
  scope: "plant" | "site" | "area" | "line" | "machine";
  id: number | null;
  preset: string;
  from: string | null;
  to: string | null;
  groupBy: GroupBy;
  compare: boolean;
  /** API sorgu dizesi (scope, id, preset veya from/to) */
  query: string;
  scopeLabel: string;
  hierarchy: HierarchyArea[];
  /** Kurulumda birden çok fabrika var: kapsam seçicide fabrika seviyesi görünür */
  multiSite: boolean;
  /** "Bu vardiya" ve vardiya gruplaması kullanılabilir mi (kapsam tek fabrikada olmalı) */
  shiftViews: boolean;
}

export function defaultGroupBy(preset: string): GroupBy {
  return preset === "last_7_days" ? "day" : preset === "this_month" ? "day" : "hour";
}

export function useReportFilters(): ReportFilters & {
  setScope: (v: string) => void;
  setPreset: (v: string) => void;
  setRange: (from: string, to: string) => void;
  setGroupBy: (v: GroupBy) => void;
  setCompare: (v: boolean) => void;
} {
  const [scopeKey, setScope] = useUrlState("scope", "plant");
  const [presetRaw] = useUrlState("preset", "today");
  const [from] = useUrlState("from", "");
  const [to] = useUrlState("to", "");
  const [groupByRaw, setGroupByRaw] = useUrlState<string>("group", "");
  // Birlikte değişen parametreler tek güncellemede yazılır (bkz. useSetUrlParams)
  const setParams = useSetUrlParams();
  const [compare, setCompareRaw] = useUrlState("compare", "0");
  const hierarchy = useQuery({ queryKey: ["hierarchy"], queryFn: () => api<HierarchyArea[]>("/api/hierarchy") });
  const sites = useSites().data ?? [];
  const multiSite = sites.length > 1;

  const [scope, idRaw] = scopeKey.split(":") as [ReportFilters["scope"], string | undefined];
  const id = idRaw ? Number(idRaw) : null;
  // İki fabrikayı kapsayan görünümde vardiyalar farklı olabilir: vardiya ön ayarı ve gruplaması kullanılmaz
  const shiftViews = !(multiSite && scope === "plant");
  const preset = !shiftViews && presetRaw === "current_shift" ? "today" : presetRaw;
  const groupByWanted = (groupByRaw || defaultGroupBy(preset)) as GroupBy;
  const groupBy = !shiftViews && groupByWanted === "shift" ? "hour" : groupByWanted;

  const scopeLabel = useMemo(() => {
    const h = hierarchy.data ?? [];
    if (scope === "site") return sites.find((s) => s.id === id)?.name ?? "Fabrika";
    if (scope === "area") return h.find((a) => a.id === id)?.name ?? "Alan";
    if (scope === "line") return h.flatMap((a) => a.lines).find((l) => l.id === id)?.name ?? "Hat";
    if (scope === "machine") return h.flatMap((a) => a.lines.flatMap((l) => l.machines)).find((m) => m.id === id)?.name ?? "Makine";
    return multiSite ? "Tüm fabrikalar" : "Tüm fabrika";
  }, [hierarchy.data, sites, multiSite, scope, id]);

  const params = new URLSearchParams({ scope });
  if (id !== null) params.set("id", String(id));
  if (preset === "custom" && from && to) {
    params.set("from", from);
    params.set("to", to);
  } else params.set("preset", preset === "custom" ? "today" : preset);

  return {
    scope,
    id,
    preset,
    from: from || null,
    to: to || null,
    groupBy,
    compare: compare === "1",
    query: params.toString(),
    scopeLabel,
    hierarchy: hierarchy.data ?? [],
    multiSite,
    shiftViews,
    setScope,
    setPreset: (v) => {
      const changes: Record<string, string | null> = { preset: v === "today" ? null : v, group: null };
      if (v === "custom" && !(from && to)) {
        // Özel aralık boş açılmasın: son 24 saat (dakikaya yuvarlı)
        const now = new Date(Math.floor(Date.now() / 60_000) * 60_000);
        changes.from = new Date(now.getTime() - 86_400_000).toISOString();
        changes.to = now.toISOString();
      }
      setParams(changes);
    },
    setRange: (f, t) => setParams({ from: f, to: t }),
    setGroupBy: (v) => setGroupByRaw(v),
    setCompare: (v) => setCompareRaw(v ? "1" : "0"),
  };
}

/** Alanın herhangi bir yerine tıklanınca takvim açılsın (yalnızca küçük takvim ikonuna değil). */
function openPicker(e: React.MouseEvent<HTMLInputElement>) {
  try {
    e.currentTarget.showPicker();
  } catch {
    /* desteklenmiyor veya zaten açık */
  }
}

/** Alan → hat → makine seçenekleri. Tekil makinede hat seviyesi atlanır (makine doğrudan alanın altında). */
function areaOptions(areas: HierarchyArea[], indent: string) {
  return areas.flatMap((a) => [
    <option key={`a${a.id}`} value={`area:${a.id}`}>{indent}{a.name} (alan)</option>,
    ...a.lines.filter((l) => !l.is_standalone).map((l) => (
      <option key={`l${l.id}`} value={`line:${l.id}`}>{indent}{"  "}{l.name}</option>
    )),
    ...a.lines.flatMap((l) =>
      l.machines.map((m) => (
        <option key={`m${m.id}`} value={`machine:${m.id}`}>{indent}{"    "}{m.name} ({m.code})</option>
      )),
    ),
  ]);
}

export function FilterBar({ f }: { f: ReturnType<typeof useReportFilters> }) {
  const scopeValue = f.id === null ? f.scope : `${f.scope}:${f.id}`;
  const sites = useSites().data ?? [];
  return (
    <div className="sticky top-0 z-10 -mx-4 mb-5 border-b border-line bg-page/95 px-4 py-3 backdrop-blur md:-mx-6 md:px-6 lg:-mx-8 lg:px-8">
      <div className="flex flex-wrap items-center gap-3">
        <Select aria-label="Kapsam" value={scopeValue} onChange={(e) => f.setScope(e.target.value)} className="w-auto min-w-48">
          <option value="plant">{f.multiSite ? "Tüm fabrikalar" : "Tüm fabrika"}</option>
          {f.multiSite
            ? sites.map((site) => (
                <optgroup key={site.id} label={site.name}>
                  <option value={`site:${site.id}`}>{site.name} (fabrika)</option>
                  {areaOptions(f.hierarchy.filter((a) => a.site_id === site.id), "  ")}
                </optgroup>
              ))
            : f.hierarchy.map((a) => (
                <optgroup key={a.id} label={a.name}>
                  {areaOptions([a], "")}
                </optgroup>
              ))}
        </Select>

        <Segmented label="Zaman aralığı" value={f.preset} onChange={f.setPreset}
          options={PRESETS.filter((p) => f.shiftViews || p.value !== "current_shift").map((p) => ({ value: p.value, label: p.label }))} />

        {f.preset === "custom" && (
          <div className="flex items-center gap-2">
            <CalendarRange className="size-4 text-muted" aria-hidden />
            <Input
              type="datetime-local"
              aria-label="Başlangıç"
              onClick={openPicker}
              className="w-auto"
              value={f.from ? isoToLocalInput(f.from) : ""}
              onChange={(e) => e.target.value && f.setRange(localInputToIso(e.target.value), f.to ?? new Date().toISOString())}
            />
            <span className="text-muted">–</span>
            <Input
              type="datetime-local"
              aria-label="Bitiş"
              onClick={openPicker}
              className="w-auto"
              value={f.to ? isoToLocalInput(f.to) : ""}
              onChange={(e) => e.target.value && f.setRange(f.from ?? new Date(Date.now() - 86_400_000).toISOString(), localInputToIso(e.target.value))}
            />
          </div>
        )}

        <Segmented
          label="Dönem"
          value={f.groupBy}
          options={[
            { value: "hour" as const, label: "Saat" },
            ...(f.shiftViews ? [{ value: "shift" as const, label: "Vardiya" }] : []),
            { value: "day" as const, label: "Gün" },
            { value: "week" as const, label: "Hafta" },
          ]}
          onChange={(v) => f.setGroupBy(v as GroupBy)}
        />

        <Checkbox label="Önceki dönemle karşılaştır" checked={f.compare} onChange={(e) => f.setCompare(e.target.checked)} />
      </div>
    </div>
  );
}
