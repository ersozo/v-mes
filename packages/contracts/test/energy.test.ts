import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { ENERGY_FIELDS, energyPayloadSchema, meterTopic, parseTopic } from "../src/index.js";

const vector = JSON.parse(readFileSync(new URL("../test-vectors/energy.json", import.meta.url), "utf8")) as {
  stride: number;
  fields: { key: string; scl: string; type: string; offset: string }[];
};
const scl = readFileSync(new URL("../../../docs/plc/EnergyMeter.scl", import.meta.url), "utf8");

describe("enerji analizörü sözleşmesi", () => {
  it("alan listesi ortak vektörle aynıdır", () => {
    expect([...ENERGY_FIELDS].sort()).toEqual(vector.fields.map((f) => f.key).sort());
  });

  it("PLC kaynağındaki alan sırası ve tipler vektördeki ofsetleri verir", () => {
    const TYPES: Record<string, [string, number]> = { Bool: ["X", 0], Word: ["WORD", 2], Real: ["REAL", 4], UDInt: ["DWORD", 4] };
    const body = scl.slice(scl.indexOf("STRUCT"), scl.indexOf("END_STRUCT"));
    let offset = 0;
    let bit = 0;
    const fields: { scl: string; type: string; offset: string }[] = [];
    for (const [, name, t, n] of body.matchAll(/^\s+(\w+) : (?:Array\[0\.\.(\d+)\] of )?(\w+);/gm).map((m) => [m[0], m[1]!, m[3]!, m[2]] as const)) {
      if (t === "Bool") {
        fields.push({ scl: name, type: "X", offset: `${offset}.${bit++}` });
        continue;
      }
      if (bit > 0) { offset += 2; bit = 0; }   // bitlerden sonra word sınırına hizalanır
      if (n !== undefined) { offset += 4 * (Number(n) + 1); continue; }   // yedek dizi
      const [type, size] = TYPES[t]!;
      fields.push({ scl: name, type, offset: String(offset) });
      offset += size;
    }
    expect(fields).toEqual(vector.fields.map(({ scl: s, type, offset: o }) => ({ scl: s, type, offset: o })));
    expect(offset).toBe(vector.stride);
  });

  it("topic üretir ve çözümler", () => {
    expect(meterTopic("buzdolabi", "ana-pano", "telemetry")).toBe("buzdolabi/_meter/ana-pano/telemetry");
    expect(parseTopic(meterTopic("buzdolabi", "ana-pano", "telemetry"))).toEqual({ kind: "meter_telemetry", site: "buzdolabi", meter: "ana-pano" });
    expect(parseTopic("buzdolabi/_meter/ana-pano/status")).toEqual({ kind: "meter_status", site: "buzdolabi", meter: "ana-pano" });
    expect(parseTopic("buzdolabi/_meter/Ana/status")).toBeNull();
    expect(parseTopic("buzdolabi/_meter/a/heartbeat")).toBeNull();
    expect(() => meterTopic("Buzdolabi", "ana-pano", "status")).toThrow();
  });

  it("payload: durum alanları zorunlu, bilinmeyen alan reddedilir", () => {
    const base = { v: 1, meter_code: "m", ts: "2026-12-25T10:00:00.000Z" };
    const status = { comm_ok: true, enabled: true, update_count: 5 };
    expect(energyPayloadSchema.safeParse({ ...base, values: { ...status, p_total: 1200.5 } }).success).toBe(true);
    expect(energyPayloadSchema.safeParse({ ...base, values: { p_total: 1 } }).success).toBe(false);
    expect(energyPayloadSchema.safeParse({ ...base, values: { ...status, foo: 1 } }).success).toBe(false);
  });
});
