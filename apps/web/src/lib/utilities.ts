// Aylık birim fiyatlar: tipler ve Türkçe sayı girişi.

export interface Utility { id: number; code: string | null; name: string; unit: string; has_prices: boolean }

export interface UtilityPrice {
  utility_id: number;
  /** "YYYY-MM" */
  month: string;
  unit_price: number;
  invoice_quantity: number | null;
  invoice_amount: number | null;
  note: string | null;
}

/**
 * Faturadaki gibi yazılmış sayı ("1.234,56", "3,493698", "1234.56"). Boş → null, geçersiz → NaN.
 * "1.234" hem bin iki yüz otuz dört hem 1,234 olabilir: tahmin etmek yerine geçersiz sayılır.
 */
export function parseAmount(text: string): number | null {
  const s = text.replace(/[\s₺]/g, "");
  if (!s) return null;
  if (/^\d{1,3}(\.\d{3})+,\d+$/.test(s) || /^\d+,\d+$/.test(s)) return Number(s.replaceAll(".", "").replace(",", "."));
  if (/^\d{1,3}(\.\d{3}){2,}$/.test(s)) return Number(s.replaceAll(".", ""));
  if (/^\d+$/.test(s) || (/^\d+\.\d+$/.test(s) && !/^[1-9]\d{0,2}\.\d{3}$/.test(s))) return Number(s);
  return NaN;
}

const input = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 6, useGrouping: false });
/** Kayıtlı sayının giriş alanındaki hali (binlik ayraçsız). */
export const amountText = (v: number | null | undefined): string => (v === null || v === undefined ? "" : input.format(v));

/** Birim fiyat: 2–6 ondalık. */
export const priceText = (v: number | null | undefined): string => (v === null || v === undefined ? "—" : v.toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 6 }));

/** Tutar: ₺12.345; küçük tutarda kuruşlu. */
export function lira(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const digits = Math.abs(v) >= 10_000 ? 0 : 2;
  return `${v.toLocaleString("tr-TR", { minimumFractionDigits: digits, maximumFractionDigits: digits })} ₺`;
}
