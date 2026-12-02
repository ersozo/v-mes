import { describe, expect, it } from "vitest";
import { buildScopeTree, describeScope, normalizeScope, parseScope, resolveScope } from "../dashboard-scope";
import type { HierarchyArea, Machine, Site } from "../types";

const m = (id: number, line_id: number, is_active = true) => ({ id, line_id, code: `m${id}`, name: `Makine ${id}`, is_active }) as Machine;
const line = (id: number, area_id: number, machines: Machine[], is_standalone = false) =>
  ({ id, area_id, slug: `l${id}`, name: `Hat ${id}`, sort_order: 0, is_standalone, machines });

// Fabrika 1: alan 10 (hat 100: 1,2 · hat 101: 3) + alan 11 (hat 110: 4). Fabrika 2: alan 20 (hat 200: 5, pasif 6)
const hierarchy: HierarchyArea[] = [
  { id: 10, site_id: 1, slug: "a10", name: "Montaj", sort_order: 0, lines: [line(100, 10, [m(1, 100), m(2, 100)]), line(101, 10, [m(3, 101)], true)] },
  { id: 11, site_id: 1, slug: "a11", name: "CNC", sort_order: 1, lines: [line(110, 11, [m(4, 110)])] },
  { id: 20, site_id: 2, slug: "a20", name: "Pres", sort_order: 0, lines: [line(200, 20, [m(5, 200), m(6, 200, false)])] },
  { id: 21, site_id: 2, slug: "a21", name: "Boş", sort_order: 1, lines: [line(210, 21, [])] },
];
const sites: Site[] = [
  { id: 1, slug: "f1", name: "Fabrika 1", sort_order: 0 },
  { id: 2, slug: "f2", name: "Fabrika 2", sort_order: 1 },
];
const tree = buildScopeTree(hierarchy, sites);
const ids = (s: Set<number> | null) => (s ? [...s].sort((a, b) => a - b) : null);

describe("canlı panel birim seçimi", () => {
  it("ağaç yalnızca etkin makineleri ve makinesi olan dalları içerir", () => {
    expect(tree.map((s) => s.areas.map((a) => a.name))).toEqual([["Montaj", "CNC"], ["Pres"]]);
    expect(tree[1]!.areas[0]!.lines[0]!.machines.map((x) => x.id)).toEqual([5]);
  });

  it("bozuk ve tekrarlanan anahtarlar atlanır", () => {
    expect(parseScope("line:100, area:x,machine:3,line:100,,foo:1")).toEqual(["line:100", "machine:3"]);
    expect(parseScope(null)).toEqual([]);
  });

  it("seçim üst birimden makinelere çözülür; boş seçim = hepsi", () => {
    expect(resolveScope(tree, [])).toBeNull();
    expect(ids(resolveScope(tree, ["area:10"]))).toEqual([1, 2, 3]);
    expect(ids(resolveScope(tree, ["site:2", "machine:4"]))).toEqual([4, 5]);
    // Ağaçta olmayan (silinmiş) birimler yok sayılır
    expect(ids(resolveScope(tree, ["line:999"]))).toEqual([]);
  });

  it("hatta sonradan eklenen makine hat seçiliyken kendiliğinden görünür", () => {
    const grown = buildScopeTree([{ ...hierarchy[0]!, lines: [line(100, 10, [m(1, 100), m(2, 100), m(7, 100)])] }], sites);
    expect(ids(resolveScope(grown, ["line:100"]))).toEqual([1, 2, 7]);
  });

  it("en sade seçim: tamamı seçili birim tek anahtar, her şey seçiliyse boş", () => {
    expect(normalizeScope(tree, new Set([1, 2, 3, 4, 5]))).toEqual([]);
    expect(normalizeScope(tree, new Set([1, 2, 3, 4]))).toEqual(["site:1"]);
    expect(normalizeScope(tree, new Set([1, 2, 3, 5]))).toEqual(["area:10", "site:2"]);
    expect(normalizeScope(tree, new Set([1, 2]))).toEqual(["line:100"]);
    // Hattan bir makine çıkarılınca kalanlar tek tek tutulur
    expect(normalizeScope(tree, new Set([1, 4]))).toEqual(["machine:1", "area:11"]);
  });

  it("normalize edilen seçim aynı makinelere çözülür", () => {
    for (const sel of [[1], [2, 3], [1, 2, 3, 4], [3, 5], [4, 5]]) {
      expect(ids(resolveScope(tree, normalizeScope(tree, new Set(sel))))).toEqual(sel);
    }
  });

  it("şerit adları", () => {
    expect(describeScope(tree, ["area:10", "machine:5", "line:999"])).toEqual(["Montaj", "Makine 5"]);
  });
});
