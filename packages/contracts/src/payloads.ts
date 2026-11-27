// MQTT payload sözleşmeleri (Node-RED → EMQX → Ingestion).

import { z } from "zod";
import { slugSchema } from "./topics.js";
import { MAX_ALARM_WORDS, TAG_NAME_PATTERN } from "./plc.js";

/** DB içindeki en büyük bit indeksi (65535. baytın 7. biti). */
const MAX_ALARM_BIT = 65536 * 8 - 1;

export const PAYLOAD_VERSION = 1;

/** UTC ISO-8601 zaman damgası; saat dilimi ofseti yerine "Z" zorunlu. */
export const utcTimestampSchema = z.iso.datetime({ offset: false });

/** Tag değeri: sonlu sayı veya boolean (boolean veritabanına 0/1 olarak yazılır). */
export const tagValueSchema = z.union([z.number().refine(Number.isFinite, "sonlu bir sayı olmalı"), z.boolean()]);

export const telemetryPayloadSchema = z.object({
  v: z.literal(PAYLOAD_VERSION),
  machine_code: slugSchema,
  ts: utcTimestampSchema,
  tags: z
    .record(z.string().regex(TAG_NAME_PATTERN, "geçersiz tag adı"), tagValueSchema)
    .refine((tags) => Object.keys(tags).length > 0, "en az bir tag içermeli")
    .refine((tags) => Object.keys(tags).length <= 256, "en fazla 256 tag"),
  /**
   * Aktif alarm bitleri (ARCHITECTURE §14.2): DB numarası → `bayt * 8 + bit` listesi. Makinede alarm tag'i
   * yoksa veya okunamadıysa alan yoktur; boş nesne/liste = aktif alarm yok. Edge, alarm word'lerini
   * `tags` içinde göndermez.
   */
  alarms: z
    .record(
      z.string().regex(/^[1-9]\d{0,4}$/, "DB numarası olmalı"),
      z.array(z.number().int().min(0).max(MAX_ALARM_BIT)).max(MAX_ALARM_WORDS * 16),
    )
    .optional(),
});
export type TelemetryPayload = z.infer<typeof telemetryPayloadSchema>;

export const statusPayloadSchema = z.object({
  v: z.literal(PAYLOAD_VERSION),
  machine_code: slugSchema,
  ts: utcTimestampSchema,
  online: z.boolean(),
  error: z.string().max(500).optional(),
});
export type StatusPayload = z.infer<typeof statusPayloadSchema>;

export const heartbeatPayloadSchema = z.object({
  v: z.literal(PAYLOAD_VERSION),
  edge_id: slugSchema,
  ts: utcTimestampSchema,
});
export type HeartbeatPayload = z.infer<typeof heartbeatPayloadSchema>;

/** Boolean tag değerlerini 0/1'e çevirir (veritabanındaki float kolonu için). */
export function tagValueToNumber(value: number | boolean): number {
  return typeof value === "boolean" ? (value ? 1 : 0) : value;
}
