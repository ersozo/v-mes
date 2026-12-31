import { describe, expect, it } from "vitest";
import { counterDelta, EnergyIngestor, type EnergyBatch } from "../src/energy.js";
import type { Logger } from "../src/logger.js";

const T0 = Date.UTC(2026, 11, 25, 10, 0, 0);
const log = { info() {}, warn() {}, error() {} } as unknown as Logger;

function setup(maxPowerKw = 5000) {
  const batches: EnergyBatch[] = [];
  const store = { fail: false, writeEnergy: async (b: EnergyBatch) => { if (store.fail) throw new Error("db"); batches.push(b); } };
  const e = new EnergyIngestor(store, 300_000, log);
  e.setMeters([{ id: 1, code: "m", siteSlug: "f1", maxPowerKw }]);
  const send = (s: number, values: Record<string, number | boolean>) =>
    e.handleTelemetry("m", { v: 1, meter_code: "m", ts: new Date(T0 + s * 1000).toISOString(), values: { comm_ok: true, enabled: true, ...values } }, T0 + s * 1000, 1000);
  const total = (gap: boolean) =>
    batches.flatMap((b) => b.deltas).filter((d) => d.kind === "e_active_import" && d.isGap === gap).reduce((s, d) => s + d.delta, 0);
  return { e, store, batches, send, total };
}

describe("counterDelta", () => {
  it.each([
    [100, 150, 1000, { delta: 50 }],
    [100, 100_000, 1000, { delta: 0, event: "anomaly" }],
    [4_294_967_290, 4, 1000, { delta: 10, event: "wrap" }],
    [900_000, 30, 1000, { delta: 30, event: "reset" }],
    [900_000, 500_000, 1000, { delta: 0, event: "anomaly" }],
    // Birim kWh → Wh değişince 32 biti aşan endeks 1000 kat düşer; negatif artış yazılırsa bütün analizörlerin kaydı durur
    [31_686_839_060, 31_686_839, 1000, { delta: 0, event: "anomaly" }],
    [31_686_839_060, 0, 1000, { delta: 0, event: "reset" }],
  ])("%d → %d", (prev, value, limit, expected) => {
    expect(counterDelta(prev, value, limit)).toEqual(expected);
  });
});

describe("EnergyIngestor", () => {
  it("artışı 15 dakikalık kovaya, ölçümü dakikalık ortalamaya yazar", async () => {
    const { e, batches, send, total } = setup();
    send(0, { update_count: 1, e_active_import: 1000, p_total: 999 });   // referans
    send(5, { update_count: 2, e_active_import: 1010, p_total: 100 });
    send(10, { update_count: 3, e_active_import: 1015, p_total: 300 });
    send(15, { update_count: 3, e_active_import: 1015, p_total: 300 });  // PLC henüz yeni okuma yapmadı
    await e.flush(T0 + 80_000);
    // ilk işlenen örnek sayacın başlangıç değeridir
    expect(total(false)).toBe(5);
    const s = batches.flatMap((b) => b.samples);
    expect(s).toHaveLength(1);
    expect(s[0]).toMatchObject({ samples: 2, pTotalMax: 300 });
    expect(s[0]!.avg[12]).toBe(200);
    expect(s[0]!.avg[0]).toBeNull();
  });

  it("haberleşme hatasında ve PLC yeniden başlayınca sıfır değerler tüketimi bozmaz", async () => {
    const { e, send, total, batches } = setup();
    send(0, { update_count: 7, e_active_import: 500_000 });
    send(5, { update_count: 8, e_active_import: 500_001 });
    send(10, { comm_ok: false, update_count: 0, e_active_import: 0, error_code: 5 });
    send(15, { update_count: 1, e_active_import: 500_004 });
    await e.flush(T0 + 16_000, true);
    expect(total(false)).toBe(3);
    expect(batches.at(-1)!.statuses[0]).toMatchObject({ commOk: true, errorCode: 0 });
  });

  it("uzun kesintiden sonraki artış zamanı belirsiz olarak ayrılır", async () => {
    const { e, send, total } = setup();
    send(0, { update_count: 1, e_active_import: 0 });
    send(5, { update_count: 2, e_active_import: 100 });
    send(8 * 3600, { update_count: 3, e_active_import: 400_100 });  // 8 saatte 4.000 kWh
    send(8 * 3600 + 5, { update_count: 4, e_active_import: 400_110 });
    await e.flush(T0 + 9 * 3600_000, true);
    expect(total(true)).toBe(400_000);
    expect(total(false)).toBe(10);
  });

  it("yazılamayan veriyi kaybetmez ve iki kez yazmaz", async () => {
    const { e, store, send, total } = setup();
    send(0, { update_count: 1, e_active_import: 10 });
    send(5, { update_count: 2, e_active_import: 10 });
    send(10, { update_count: 3, e_active_import: 14 });
    store.fail = true;
    await e.flush(T0 + 11_000);
    expect(e.lastError).toContain("db");
    send(15, { update_count: 4, e_active_import: 20 });
    store.fail = false;
    await e.flush(T0 + 100_000);
    expect(total(false)).toBe(10);
    expect(e.lastError).toBeNull();
  });

  it("kayıtsız analizörü reddeder", () => {
    const { e } = setup();
    expect(e.handleTelemetry("x", {}, T0, 0)).toContain("kayıtlı");
    expect(e.siteOf("x")).toBeUndefined();
    expect(e.siteOf("m")).toBe("f1");
  });
});
