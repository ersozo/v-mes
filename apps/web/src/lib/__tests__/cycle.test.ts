import { describe, expect, it } from "vitest";
import { liveCycle, type CountSample } from "../cycle";

const T0 = Date.UTC(2026, 10, 20, 9, 0, 0);
/** Saniyede bir okuma; her `cycle` saniyede bir parça (ilk parça `offset` sn'de). */
function samples(seconds: number, cycle: number, offset = 0, base = 1000): CountSample[] {
  return Array.from({ length: seconds + 1 }, (_, s) => ({ t: T0 + s * 1000, v: base + (s >= offset ? Math.floor((s - offset) / cycle) + 1 : 0) }));
}

describe("liveCycle", () => {
  it("19 sn'lik makinede çevrimi pencere hizasından bağımsız ölçer", () => {
    for (const offset of [0, 7, 18]) {
      const r = liveCycle(samples(120, 19, offset), T0 + 120_000)!;
      expect(r.cycleSeconds).toBeCloseTo(19, 5);
      expect(r.perMinute).toBeCloseTo(60 / 19, 5);
    }
  });

  it("tek artışla ölçmez; makine durunca eski değeri göstermez", () => {
    expect(liveCycle(samples(20, 19, 5), T0 + 20_000)).toBeNull();      // yalnızca 5. sn'de bir artış
    const s = samples(120, 19);
    expect(liveCycle(s, T0 + 120_000)).not.toBeNull();
    // Son artış 114. sn'de; 3 × 19 = 57 sn'den uzun süre artış yok → null
    expect(liveCycle(s, T0 + 172_000)).toBeNull();
  });

  it("sayaç sıfırlanması/taşması sonrasını kullanır", () => {
    const before = samples(60, 10, 0, 65_530);
    const after = samples(60, 19, 3, 0).map((x) => ({ ...x, t: x.t + 61_000 }));
    expect(liveCycle([...before, ...after], T0 + 121_000)!.cycleSeconds).toBeCloseTo(19, 5);
  });

  it("yavaş makinede (90 sn çevrim) en az son 3 artışla ölçer; hızlıda son 2 dakikayı kullanır", () => {
    expect(liveCycle(samples(600, 90, 10), T0 + 600_000)!.cycleSeconds).toBeCloseTo(90, 5);
    // 10 dk önce 30 sn'lik çevrim, son 2 dk 20 sn'lik: güncel değer 20 sn
    const old = samples(480, 30, 0);
    // eski son parça 480. sn'de; yeni dönemin ilk parçası 20 sn sonra (500. sn), sonra 20 sn'de bir
    const fresh = samples(120, 20, 5, old[old.length - 1]!.v).map((x) => ({ ...x, t: x.t + 495_000 })).filter((x) => x.t > T0 + 480_000);
    expect(liveCycle([...old, ...fresh], T0 + 615_000)!.cycleSeconds).toBeCloseTo(20, 5);
  });
});
