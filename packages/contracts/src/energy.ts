// Enerji analizörü veri sözleşmesi. PLC analizörü okur ve DB_Energy'ye yazar (docs/plc/EnergyMeter.scl);
// edge bu DB'yi S7 ile okur. Alan listesi mes_api/energy.py ile aynıdır (test-vectors/energy.json).

import { z } from "zod";
import { PAYLOAD_VERSION, tagValueSchema, utcTimestampSchema } from "./payloads.js";
import { slugSchema } from "./topics.js";

/** Anlık ölçümler (REAL): V, A, W, var, VA, %, Hz. */
export const ENERGY_MEASUREMENTS = [
  "u_l1n", "u_l2n", "u_l3n", "u_l12", "u_l23", "u_l31",
  "i_l1", "i_l2", "i_l3",
  "p_l1", "p_l2", "p_l3", "p_total",
  "q_l1", "q_l2", "q_l3", "q_total",
  "s_l1", "s_l2", "s_l3", "s_total",
  "thd_u_l1", "thd_u_l2", "thd_u_l3", "thd_i_l1", "thd_i_l2", "thd_i_l3",
  "frequency",
] as const;
export type EnergyMeasurement = (typeof ENERGY_MEASUREMENTS)[number];

/** Kümülatif sayaçlar (UDInt). Enerji birimi 0,01 kWh / 0,01 kvarh; production_count adettir. */
export const ENERGY_COUNTERS = ["e_active_import", "e_reactive_q1", "e_reactive_q4", "production_count", "e_active_export"] as const;
export type EnergyCounter = (typeof ENERGY_COUNTERS)[number];

/** comm_ok: PLC'nin son Modbus okuması başarılı; update_count: her başarılı okumada artar (donmuş veri tespiti). */
export const ENERGY_STATUS_FIELDS = ["comm_ok", "enabled", "error_code", "update_count"] as const;

export const ENERGY_FIELDS = [...ENERGY_STATUS_FIELDS, ...ENERGY_MEASUREMENTS, ...ENERGY_COUNTERS] as const;

export const energyPayloadSchema = z.object({
  v: z.literal(PAYLOAD_VERSION),
  meter_code: slugSchema,
  ts: utcTimestampSchema,
  // Analizörün vermediği (NaN) ölçümler edge'de elenir; bu yüzden ölçümler isteğe bağlıdır.
  values: z
    .partialRecord(z.enum(ENERGY_FIELDS), tagValueSchema)
    .refine((v) => v.comm_ok !== undefined && v.enabled !== undefined && v.update_count !== undefined, "comm_ok, enabled ve update_count zorunlu"),
});
export type EnergyPayload = z.infer<typeof energyPayloadSchema>;

export const meterStatusPayloadSchema = z.object({
  v: z.literal(PAYLOAD_VERSION),
  meter_code: slugSchema,
  ts: utcTimestampSchema,
  online: z.boolean(),
  error: z.string().max(500).optional(),
});
