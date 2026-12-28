// UNS (Unified Namespace) topic yardımcıları — ISA-95 hiyerarşisi (ARCHITECTURE §4).
//   {site}/{area}/{machine}/telemetry
//   {site}/{area}/{machine}/status
//   {site}/_edge/{edge_id}/heartbeat
//   {site}/_meter/{meter}/telemetry | status   (enerji analizörü)
// Kök, fabrikanın slug'ıdır (sabit bir kök yoktur). Hat topic'te yer almaz: makine kodu kurulum genelinde benzersizdir,
// hat yalnızca planlama/raporlama birimidir; makine başka hatta taşınınca topic değişmez.

import { z } from "zod";

/** Edge mesajlarını makine ağacından ayıran segment; alt çizgi slug kuralına uymadığı için alan adıyla çakışmaz. */
export const EDGE_SEGMENT = "_edge";
/** Enerji analizörü mesajları (ARCHITECTURE §14.3). */
export const METER_SEGMENT = "_meter";

/** Fabrika, alan, makine ve edge kimlikleri için ortak kural: küçük harf, rakam, tire. */
export const SLUG_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/;
export const slugSchema = z.string().regex(SLUG_PATTERN, "yalnızca küçük harf, rakam ve tire (başta/sonda tire olamaz), en fazla 64 karakter");

// Analizör topic'leri telemetry/status kalıplarına zaten uyar; ayrı abonelik mesajların iki kez gelmesine yol açar.
export const SUBSCRIPTIONS = {
  telemetry: "+/+/+/telemetry",
  status: "+/+/+/status",
  heartbeat: `+/${EDGE_SEGMENT}/+/heartbeat`,
} as const;

export interface MachinePath {
  site: string;
  area: string;
  machine: string;
}

export type ParsedTopic =
  | ({ kind: "telemetry" | "status" } & MachinePath)
  | { kind: "heartbeat"; site: string; edgeId: string }
  | { kind: "meter_telemetry" | "meter_status"; site: string; meter: string };

function assertSlug(value: string, label: string): void {
  if (!SLUG_PATTERN.test(value)) {
    throw new Error(`Geçersiz ${label}: "${value}"`);
  }
}

export function telemetryTopic(path: MachinePath): string {
  return machineTopic(path, "telemetry");
}

export function statusTopic(path: MachinePath): string {
  return machineTopic(path, "status");
}

export function meterTopic(site: string, meter: string, leaf: "telemetry" | "status"): string {
  assertSlug(site, "fabrika");
  assertSlug(meter, "analizör kodu");
  return `${site}/${METER_SEGMENT}/${meter}/${leaf}`;
}

export function heartbeatTopic(site: string, edgeId: string): string {
  assertSlug(site, "fabrika");
  assertSlug(edgeId, "edge kimliği");
  return `${site}/${EDGE_SEGMENT}/${edgeId}/heartbeat`;
}

function machineTopic(path: MachinePath, leaf: "telemetry" | "status"): string {
  assertSlug(path.site, "fabrika");
  assertSlug(path.area, "alan");
  assertSlug(path.machine, "makine kodu");
  return `${path.site}/${path.area}/${path.machine}/${leaf}`;
}

/** Topic'i çözümler; UNS kalıbına uymayan topic'ler için null döner. */
export function parseTopic(topic: string): ParsedTopic | null {
  const parts = topic.split("/");
  if (parts.length !== 4) return null;
  const [site, second, third, leaf] = parts as [string, string, string, string];
  if (!SLUG_PATTERN.test(site)) return null;

  if (second === EDGE_SEGMENT) {
    return leaf === "heartbeat" && SLUG_PATTERN.test(third) ? { kind: "heartbeat", site, edgeId: third } : null;
  }

  if (second === METER_SEGMENT) {
    if ((leaf !== "telemetry" && leaf !== "status") || !SLUG_PATTERN.test(third)) return null;
    return { kind: `meter_${leaf}`, site, meter: third };
  }

  if (leaf !== "telemetry" && leaf !== "status") return null;
  if (!SLUG_PATTERN.test(second) || !SLUG_PATTERN.test(third)) return null;
  return { kind: leaf, site, area: second, machine: third };
}
