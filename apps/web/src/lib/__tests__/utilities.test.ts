import { describe, expect, it } from "vitest";
import { amountText, lira, parseAmount, priceText } from "../utilities";

describe("fatura sayıları", () => {
  it("Türkçe ve noktalı ondalık yazımı okunur", () => {
    expect(["3,493698", "1.234,56", "12.345.678", "1234.56", "1234", " 5 ₺", "0.125"].map(parseAmount)).toEqual([3.493698, 1234.56, 12345678, 1234.56, 1234, 5, 0.125]);
    expect(parseAmount("")).toBeNull();
  });
  it("belirsiz veya bozuk giriş kabul edilmez", () => {
    for (const s of ["1.234", "12.500", "1,234.56", "1,2,3", "abc", "-5", "12.34,5"]) expect(parseAmount(s), s).toBeNaN();
  });
  it("giriş alanına yazılan değer aynı sayıya döner", () => {
    for (const v of [3.493698, 1234, 1234.5, 12500]) expect(parseAmount(amountText(v))).toBe(v);
  });
  it("biçimler", () => {
    expect(priceText(3.5)).toBe("3,50");
    expect(lira(1234.5)).toBe("1.234,50 ₺");
    expect(lira(123456.7)).toBe("123.457 ₺");
    expect(lira(null)).toBe("—");
  });
});
