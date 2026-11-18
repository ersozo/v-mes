// Fabrika seçimi: kurulumda tek fabrika varsa hiç gösterilmez. Seçim URL'de (?site=).
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { Site } from "../lib/types";
import { useUrlState } from "../lib/url-state";
import { Select } from "./ui";

export function useSites() {
  return useQuery({ queryKey: ["sites"], queryFn: () => api<Site[]>("/api/sites"), staleTime: 60_000 });
}

/** Seçili fabrika (URL'de yoksa ilk fabrika) ve değiştirici. */
export function useSiteParam(): [Site | undefined, (id: number) => void, Site[]] {
  const sites = useSites().data ?? [];
  const [raw, setRaw] = useUrlState("site", "");
  const site = sites.find((s) => s.id === Number(raw)) ?? sites[0];
  return [site, (id) => setRaw(String(id)), sites];
}

export function SitePicker({ value, onChange, sites }: { value: Site | undefined; onChange: (id: number) => void; sites: Site[] }) {
  if (sites.length < 2) return null;
  return (
    <Select aria-label="Fabrika" className="w-auto min-w-40" value={value?.id ?? ""} onChange={(e) => onChange(Number(e.target.value))}>
      {sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
    </Select>
  );
}
