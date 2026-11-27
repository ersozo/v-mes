import { describe, expect, it } from "vitest";
import { activeCodes, bitKeyOfAddress, FaultTracker } from "../src/faults.js";
import { faultWindow } from "../src/ingestor.js";

const T0 = Date.UTC(2026, 10, 27, 8, 0, 0);
const at = (s: number) => new Date(T0 + s * 1000);
const W = { preMs: 5_000, postMs: 30_000 };

/** Saniyede bir okuma: code(s) değerini s=from..to aralığında besler. */
function feed(f: FaultTracker, from: number, to: number, code: (s: number) => number, id = 1) {
  for (let s = from; s <= to; s++) f.observe(id, at(s), code(s));
}

describe("FaultTracker.pick", () => {
  it("duruş anında aktif olan kodu alır (duruştan önce başlamış)", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 100, (s) => (s >= 98 ? 12 : 0));
    expect(f.pick(1, at(100))).toBe(12);
  });

  it("duruş anında kod yoksa sonraki pencerede ilk görüneni alır", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 160, (s) => (s >= 110 && s < 140 ? 31 : s >= 140 ? 47 : 0));
    expect(f.pick(1, at(100))).toBe(31);
  });

  it("ikincil alarm nedeni değiştirmez: ilk kod sürerken gelen ikinci kod yok sayılır", () => {
    const f = new FaultTracker(W);
    // 12 duruştan 1 sn önce başlar, 3 sn sonra PLC kodu 55'e çevirir (ör. ardışık alarm)
    feed(f, 0, 160, (s) => (s >= 99 && s < 103 ? 12 : s >= 103 ? 55 : 0));
    expect(f.pick(1, at(100))).toBe(12);
  });

  it("çalışırken de süren kod, duruş anında başlayan koda üstün gelmez", () => {
    const f = new FaultTracker(W);
    // ör. simülatördeki state_code: çalışırken 1, durunca arıza kodu
    feed(f, 0, 160, (s) => (s < 100 ? 1 : 205));
    expect(f.pick(1, at(100))).toBe(205);
    const g = new FaultTracker(W);
    feed(g, 0, 160, (s) => (s < 120 ? 7 : 31)); // uyarı 7 sürerken 20 sn sonra arıza 31
    expect(g.pick(1, at(100))).toBe(31);
  });

  it("pencereden önce başlayan kod, duruş anında (5 sn toleransla) aktifse ve yeni kod yoksa alınır", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 160, (s) => (s >= 80 ? 44 : 0)); // arıza 20 sn önce geldi, makine çevrimi bitirip durdu
    expect(f.pick(1, at(100))).toBe(44);
    const g = new FaultTracker(W);
    feed(g, 0, 160, (s) => (s >= 80 && s < 90 ? 44 : 0)); // duruştan 10 sn önce resetlendi
    expect(g.pick(1, at(100))).toBeNull();
  });

  it("duruştan hemen önce resetlenmiş kod da (pencere içinde) sayılır; çok eskisi sayılmaz", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 160, (s) => (s >= 90 && s < 97 ? 8 : s >= 40 && s < 50 ? 3 : 0));
    expect(f.pick(1, at(100))).toBe(8);
    const g = new FaultTracker(W);
    feed(g, 0, 160, (s) => (s >= 40 && s < 50 ? 3 : 0));
    expect(g.pick(1, at(100))).toBeNull();
  });

  it("pencere dışından sonra gelen kod ve hiç kod olmaması → null", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 200, (s) => (s >= 140 ? 9 : 0));
    expect(f.pick(1, at(100))).toBeNull();
    expect(new FaultTracker(W).pick(1, at(100))).toBeNull();
  });

  it("uzun süredir aktif kod duruşa atanır; makineler birbirinden bağımsızdır", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 2000, () => 21, 1); // 15 dk'dan uzun açık aralık atılmaz
    feed(f, 0, 2000, () => 0, 2);
    expect(f.pick(1, at(1990))).toBe(21);
    expect(f.pick(2, at(1990))).toBeNull();
  });

  it("ondalıklı/negatif değer tamsayıya çevrilir; sıra dışı örnek yok sayılır", () => {
    const f = new FaultTracker(W);
    f.observe(1, at(100), 12.9);
    f.observe(1, at(99), 77); // geç gelen eski örnek
    expect(f.pick(1, at(100))).toBe(12);
    const g = new FaultTracker(W);
    g.observe(1, at(100), -3);
    expect(g.pick(1, at(100))).toBe(-3);
  });

  it("eski aralıklar atılır ve forget izlenmeyen makineyi siler", () => {
    const f = new FaultTracker(W);
    feed(f, 0, 3600, (s) => (s % 2 === 0 ? 0 : 5)); // her saniye değişen kod
    // 15 dk'dan eski aralıklar atıldığı için bir saat önceki duruşa kod bulunmaz
    expect(f.pick(1, at(10))).toBeNull();
    expect(f.pick(1, at(3590))).toBe(5);
    f.forget(new Set([2]));
    expect(f.pick(1, at(3590))).toBeNull();
  });
});

describe("FaultTracker: aynı anda birden çok aktif kod (alarm bitleri)", () => {
  const feedSets = (f: FaultTracker, from: number, to: number, codes: (s: number) => number[]) => {
    for (let s = from; s <= to; s++) f.observe(1, at(s), codes(s));
  };

  it("duruştan önce başlayan uyarı sürerken pencerede gelen alarm seçilir", () => {
    const f = new FaultTracker(W);
    feedSets(f, 0, 160, (s) => [...(s >= 30 ? [111] : []), ...(s >= 102 ? [513] : [])]);
    expect(f.pick(1, at(100))).toBe(513);
  });

  it("aynı okumada başlayan alarmlardan en küçük ID; sonradan gelen ikincil alarm yok sayılır", () => {
    const f = new FaultTracker(W);
    feedSets(f, 0, 160, (s) => (s >= 101 ? [840, 525, ...(s >= 104 ? [12] : [])] : []));
    expect(f.pick(1, at(100))).toBe(525);
  });

  it("bir alarm biterken diğeri sürer: biten kapanır, süren açık kalır", () => {
    const f = new FaultTracker(W);
    feedSets(f, 0, 160, (s) => (s >= 50 && s < 80 ? [7, 9] : s >= 50 ? [9] : []));
    expect(f.pick(1, at(100))).toBe(9);
  });
});

describe("activeCodes", () => {
  const map = { bits: new Map([["10:0", 1], ["10:137", 525], ["11:8", 2]]), ignored: new Set([2, 111]) };

  it("örnekte kod bilgisi yoksa undefined (durum değişmez)", () => {
    expect(activeCodes(undefined, undefined, map)).toBeUndefined();
  });

  it("alarm bitlerini koda çevirir; uyarıları ve listede olmayanları atar", () => {
    const unknown: string[] = [];
    expect(activeCodes(undefined, { "10": [0, 137, 999], "11": [8] }, map, (k) => unknown.push(k))).toEqual([1, 525]);
    expect(unknown).toEqual(["10:999"]);
    expect(activeCodes(undefined, {}, map)).toEqual([]);
  });

  it("sayısal kod: 0 ve duruşa sayılmayan kod yok sayılır; alarm bitleriyle birleşir", () => {
    expect(activeCodes(0, undefined, map)).toEqual([]);
    expect(activeCodes(111, undefined, map)).toEqual([]);
    expect(activeCodes(47.9, { "10": [0] }, map)).toEqual([47, 1]);
  });

  it("bit adresi anahtarı", () => {
    expect(bitKeyOfAddress("DB10,X17.1")).toBe("10:137");
    expect(bitKeyOfAddress("db10,x0.0")).toBe("10:0");
    expect(bitKeyOfAddress("DB10,WORD0")).toBeNull();
  });
});

describe("faultWindow", () => {
  it("sonraki pencere min_downtime ile sınırlıdır", () => {
    expect(faultWindow({ FAULT_PRE_SECONDS: 5, FAULT_POST_SECONDS: 30 }, { minDowntimeSeconds: 60, edgeHeartbeatTimeoutSeconds: 30 }))
      .toEqual({ preMs: 5000, postMs: 30000 });
    expect(faultWindow({ FAULT_PRE_SECONDS: 5, FAULT_POST_SECONDS: 30 }, { minDowntimeSeconds: 20, edgeHeartbeatTimeoutSeconds: 30 }))
      .toEqual({ preMs: 5000, postMs: 20000 });
  });
});
