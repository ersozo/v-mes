// Canlı panelde gösterilecek birimler (kullanıcı kolaylığı; yetkilendirme değildir).
// Seçim en sade haliyle saklanır: bir birimin bütün makineleri seçiliyse birimin kendisi ("line:7"), böylece o birime
// sonradan eklenen makineler de kendiliğinden görünür. Boş seçim = hepsi.
import { useCallback, useEffect } from "react";
import { useSearchParams } from "react-router";
import type { HierarchyArea, Site } from "./types";
import { readPref, writePref } from "./url-state";

export type ScopeKind = "site" | "area" | "line" | "machine";

export interface ScopeMachine {
  id: number;
  name: string;
  code: string;
}
export interface ScopeLine {
  id: number;
  name: string;
  standalone: boolean;
  machines: ScopeMachine[];
}
export interface ScopeArea {
  id: number;
  name: string;
  lines: ScopeLine[];
}
export interface ScopeSite {
  id: number;
  name: string;
  areas: ScopeArea[];
}

/** Hiyerarşiden (yalnızca etkin makineler) fabrika → alan → hat → makine ağacı; makinesi olmayan dallar atlanır. */
export function buildScopeTree(hierarchy: HierarchyArea[], sites: Site[]): ScopeSite[] {
  const areasOf = (siteId: number): ScopeArea[] =>
    hierarchy
      .filter((a) => a.site_id === siteId)
      .map((a) => ({
        id: a.id,
        name: a.name,
        lines: a.lines
          .map((l) => ({
            id: l.id,
            name: l.name,
            standalone: l.is_standalone,
            machines: l.machines.filter((m) => m.is_active).map((m) => ({ id: m.id, name: m.name, code: m.code })),
          }))
          .filter((l) => l.machines.length > 0),
      }))
      .filter((a) => a.lines.length > 0);
  // Fabrika listesi henüz gelmemişse alanların fabrikalarından türetilir
  const siteList = sites.length ? sites : [...new Set(hierarchy.map((a) => a.site_id))].map((id) => ({ id, name: "" }) as Site);
  return siteList.map((s) => ({ id: s.id, name: s.name, areas: areasOf(s.id) })).filter((s) => s.areas.length > 0);
}

const KEY_RE = /^(site|area|line|machine):(\d+)$/;

/** "area:2,line:7" → geçerli anahtarlar (bozuk parçalar atlanır). */
export function parseScope(raw: string | null | undefined): string[] {
  if (!raw) return [];
  return [...new Set(raw.split(",").map((x) => x.trim()).filter((x) => KEY_RE.test(x)))];
}

export const formatScope = (keys: string[]): string => keys.join(",");

export function allMachineIds(tree: ScopeSite[]): number[] {
  return tree.flatMap((s) => s.areas.flatMap((a) => a.lines.flatMap((l) => l.machines.map((m) => m.id))));
}

/** Seçimin kapsadığı makineler; seçim boşsa null (= hepsi). Ağaçta artık olmayan anahtarlar yok sayılır. */
export function resolveScope(tree: ScopeSite[], keys: string[]): Set<number> | null {
  if (!keys.length) return null;
  const sel = new Set(keys);
  const out = new Set<number>();
  for (const s of tree)
    for (const a of s.areas)
      for (const l of a.lines)
        for (const m of l.machines)
          if (sel.has(`site:${s.id}`) || sel.has(`area:${a.id}`) || sel.has(`line:${l.id}`) || sel.has(`machine:${m.id}`)) out.add(m.id);
  return out;
}

/**
 * Seçili makinelerden en sade anahtar listesi: tamamı seçili birim tek anahtar olur. Her şey seçiliyse [] (= hepsi).
 */
export function normalizeScope(tree: ScopeSite[], machines: Set<number>): string[] {
  const all = allMachineIds(tree);
  if (all.length > 0 && all.every((id) => machines.has(id))) return [];
  const full = (ids: number[]) => ids.length > 0 && ids.every((id) => machines.has(id));
  const keys: string[] = [];
  for (const s of tree) {
    const sIds = s.areas.flatMap((a) => a.lines.flatMap((l) => l.machines.map((m) => m.id)));
    if (full(sIds)) {
      keys.push(`site:${s.id}`);
      continue;
    }
    for (const a of s.areas) {
      const aIds = a.lines.flatMap((l) => l.machines.map((m) => m.id));
      if (full(aIds)) {
        keys.push(`area:${a.id}`);
        continue;
      }
      for (const l of a.lines) {
        const lIds = l.machines.map((m) => m.id);
        if (full(lIds)) keys.push(`line:${l.id}`);
        else for (const id of lIds) if (machines.has(id)) keys.push(`machine:${id}`);
      }
    }
  }
  return keys;
}

/** Şerit için okunur adlar ("Montaj hattı", "CNC alanı"); ağaçta artık olmayan anahtarlar atlanır. */
export function describeScope(tree: ScopeSite[], keys: string[]): string[] {
  const names = new Map<string, string>();
  for (const s of tree) {
    names.set(`site:${s.id}`, s.name);
    for (const a of s.areas) {
      names.set(`area:${a.id}`, a.name);
      for (const l of a.lines) {
        names.set(`line:${l.id}`, l.name);
        for (const m of l.machines) names.set(`machine:${m.id}`, m.name);
      }
    }
  }
  return keys.map((k) => names.get(k)).filter((x): x is string => !!x);
}

const PARAM = "goster";
const PREF = "dashboard:goster";

/**
 * Seçim adres çubuğunda (?goster=..., yer imi / paylaşılan bağlantı) ve tarayıcıda saklanır. Adreste yoksa kayıtlı
 * tercih kullanılır ve adrese yazılır; paylaşılan bir bağlantı kişinin kayıtlı tercihini değiştirmez.
 */
export function useDashboardScope(): [string[], (keys: string[]) => void] {
  const [params, setParams] = useSearchParams();
  const fromUrl = params.get(PARAM);
  const saved = readPref(PREF) ?? "";
  const raw = fromUrl ?? saved;

  useEffect(() => {
    if (fromUrl === null && saved)
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.set(PARAM, saved);
          return next;
        },
        { replace: true },
      );
  }, [fromUrl, saved, setParams]);

  const set = useCallback(
    (keys: string[]) => {
      const v = formatScope(keys);
      writePref(PREF, v);
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (v) next.set(PARAM, v);
          else next.delete(PARAM);
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  return [parseScope(raw), set];
}
