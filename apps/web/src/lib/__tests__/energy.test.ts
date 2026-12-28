import { describe, expect, it } from "vitest";
import { change, fixed, groupsFor, limitState, meterTree, niceTicks, periodText, powerFactor, priceNote, timeTicks, topLevel, unbalance, hexWord, parseWord } from "../energy";

describe("enerji göstergeleri", () => {
  it("güç faktörü: yük yoksa tanımsız, ters yönde pozitif, 1'i aşmaz", () => {
    expect(powerFactor(90, 100)).toBeCloseTo(0.9);
    expect(powerFactor(-90, 100)).toBeCloseTo(0.9);
    expect(powerFactor(0, 0)).toBeNull();
    expect(powerFactor(undefined, 5)).toBeNull();
    expect(powerFactor(101, 100)).toBe(1);
  });
  it("dengesizlik: ortalamadan en büyük sapma", () => {
    expect(unbalance([100, 100, 100])).toBe(0);
    expect(unbalance([90, 100, 110])).toBeCloseTo(0.1);
    expect(unbalance([0, 0, 0])).toBeNull();
    expect(unbalance([1, undefined, 1])).toBeNull();
  });
  it("toplama yalnızca en üstteki aktif sayaçlar girer", () => {
    const m = (id: number, parent_id: number | null, is_active = true) => ({ id, parent_id, is_active });
    expect(topLevel([m(1, null), m(2, 1), m(3, 2), m(4, null)]).map((x) => x.id)).toEqual([1, 4]);
    // Pasif üst sayaç ölçmediği için alt sayaç toplamda yer alır
    expect(topLevel([m(1, null, false), m(2, 1)]).map((x) => x.id)).toEqual([2]);
  });
  it("zaman ekseni yerel saate ve güne hizalanır", () => {
    const at = (s: string) => new Date(s).getTime();
    const iso = (from: string, to: string) => timeTicks(at(from), at(to), 8, 180).map((t) => new Date(t).toISOString().slice(0, 16));
    // Türkiye (UTC+3) günü: 3 saatte bir, yerel 00:00'dan
    expect(iso("2026-12-24T21:00:00Z", "2026-12-25T21:00:00Z")).toEqual(["2026-12-24T21:00", "2026-12-25T00:00", "2026-12-25T03:00", "2026-12-25T06:00", "2026-12-25T09:00", "2026-12-25T12:00", "2026-12-25T15:00", "2026-12-25T18:00", "2026-12-25T21:00"]);
    // Hafta: günlük, yerel gece yarısında
    expect(iso("2026-12-18T21:00:00Z", "2026-12-25T12:00:00Z").every((t) => t.endsWith("21:00"))).toBe(true);
    // Ay: birkaç günde bir, en çok 9 çizgi
    expect(iso("2026-11-30T21:00:00Z", "2026-12-31T20:59:00Z").length).toBeLessThanOrEqual(9);
  });
  it("rapor: dönem seçenekleri, sınır durumu, değişim, etiketler", () => {
    expect(groupsFor(1)[0]).toBe("hour");
    expect(groupsFor(31)).toEqual(["day", "hour"]);
    expect(groupsFor(366)).toEqual(["month", "day"]);
    expect([0.1, 0.17, 0.2, 0.21].map((v) => limitState(v, 0.2))).toEqual(["ok", "near", "near", "over"]);
    expect(limitState(0.5, null)).toBeNull();
    expect(change(110, 100)).toBeCloseTo(0.1);
    expect(change(5, 0)).toBeNull();
    expect(["2026-12", "2026-12-05", "2026-12-05 14:15"].map((l) => periodText(l))).toEqual(["Ara 2026", "05.12.2026", "05.12.2026 14:15"]);
    expect(periodText("2026-12-05 14:15", true)).toBe("14:15");
  });
  it("eksen çizgileri yuvarlak ve en büyük değeri kapsar", () => {
    expect(niceTicks(430)).toEqual([0, 200, 400, 600]);
    expect(niceTicks(0.2)).toEqual([0, 0.05, 0.1, 0.15, 0.2]);
    expect(niceTicks(0)).toEqual([0, 1]);
  });
  it("maliyet açıklaması: eksik ve tahmini aylar", () => {
    const p = (month: string, unit_price: number | null, source_month: string | null) => ({ month, unit_price, source_month });
    expect(priceNote([p("2026-11", 4, "2026-11")])).toBe("Ölçülen kWh × aylık birim fiyat");
    expect(priceNote([p("2026-12", 4, "2026-11")])).toBe("Ara 2026 tahmini (Kas 2026 fiyatı)");
    expect(priceNote([p("2026-10", null, null)])).toBe("Elektrik birim fiyatı girilmemiş");
    expect(priceNote([p("2026-10", null, null), p("2026-11", 4, "2026-11")])).toBe("Eki 2026 için fiyat yok; maliyete dahil değil");
    expect(priceNote([])).toBe("Ölçülen kWh × aylık birim fiyat");
  });
  it("sayaç ağacı: alt sayaçlar üst sayacın altında", () => {
    const m = (id: number, parent_id: number | null) => ({ id, parent_id });
    expect(meterTree([m(2, 1), m(1, null), m(3, 2), m(4, 99)]).map((x) => [x.meter.id, x.depth])).toEqual([[1, 0], [2, 1], [3, 2], [4, 0]]);
  });
  it("sayı biçimi", () => {
    expect(fixed(1234.567, 2)).toBe("1.234,57");
    expect(fixed(null, 2)).toBe("—");
  });
});

describe("word girişi", () => {
  it("TIA, 0x ve ondalık biçimleri okur; geçersizi ayırır", () => {
    expect([parseWord("16#80C8"), parseWord("0x0"), parseWord(" 65535 ")]).toEqual([0x80c8, 0, 65535]);
    expect(parseWord(" ")).toBeNull();
    expect([parseWord("65536"), parseWord("80C8"), parseWord("-1")]).toEqual([undefined, undefined, undefined]);
    expect(hexWord(0)).toBe("16#0000");
  });
});
