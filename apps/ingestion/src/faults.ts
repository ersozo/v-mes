// PLC arıza kodu / alarm biti takibi ve duruş için kod seçimi (ARCHITECTURE §14.2).
//
// Saf mantık; I/O yapmaz. Makine başına aktif kodların (sayısal "fault_code" tag'i ve/veya alarm bitlerinden
// çevrilen HMI alarm ID'leri) değişimleri, edge zaman damgasıyla kısa bir süre bellekte tutulur. Duruş kaydı,
// duruş başladıktan min_downtime_seconds sonra açıldığı için kod o ana kadar okunmuş olur; kayıt nedeniyle
// birlikte açılır.
//
// Kod seçimi (ilk sinyal ilkesi), pencere = [başlangıç − pre, başlangıç + post]:
//   1. Pencere içinde başlayan kodlardan ilki (arıza duruşa yol açar: çoğu zaman birkaç saniye önce veya hemen
//      sonra gelir). Aynı okumada birden çok kod başlarsa en küçüğü. Sonradan gelen kodlar (ikincil alarmlar)
//      nedeni değiştirmez.
//   2. Yoksa pencereden önce başlamış ve duruş anında (pre toleransıyla) hâlâ aktif olan ilk kod (ör. makine
//      arızadan sonra çevrimi bitirip durdu).
//   Pencereden önce başlayıp hâlâ süren bir kod (makine çalışırken de duran uyarı/durum kodu) pencere içinde
//   yeni bir kod başlamışsa ona üstün gelmez.

export interface FaultWindow {
  preMs: number;
  postMs: number;
}

/** Bir kodun aktif olduğu aralık. end = null → hâlâ aktif. */
interface Segment {
  code: number;
  start: number;
  end: number | null;
}

/** Bu süreden eski, kapanmış aralıklar atılır (duruş kaydı en geç min_downtime + post sonra açılır). */
const RETAIN_MS = 15 * 60_000;
/** Kodlar çok sık değişirse bellek sınırı (makine başına). */
const MAX_SEGMENTS = 500;

interface MachineFaults {
  /** Başlangıca, eşitlikte koda göre sıralı */
  segments: Segment[];
  open: Map<number, Segment>;
  lastTs: number;
}

export class FaultTracker {
  private readonly machines = new Map<number, MachineFaults>();

  constructor(private window: FaultWindow) {}

  updateWindow(window: FaultWindow): void {
    this.window = window;
  }

  /**
   * Bir okumadaki aktif kodlar. Sayı verilirse tek kod sayılır (0 = arıza yok). Değerler tamsayıya çevrilir;
   * 0 ve geçersiz değerler yok sayılır.
   */
  observe(machineId: number, ts: Date, codes: number | Iterable<number>): void {
    const t = ts.getTime();
    let m = this.machines.get(machineId);
    if (!m) {
      m = { segments: [], open: new Map(), lastTs: t };
      this.machines.set(machineId, m);
    } else if (t < m.lastTs) {
      return; // sıra dışı örnek
    }
    m.lastTs = t;

    const active = new Set<number>();
    for (const v of typeof codes === "number" ? [codes] : codes) {
      const c = Number.isFinite(v) ? Math.trunc(v) : 0;
      if (c !== 0) active.add(c);
    }

    let changed = false;
    for (const [code, seg] of m.open) {
      if (!active.has(code)) {
        seg.end = t;
        m.open.delete(code);
        changed = true;
      }
    }
    for (const code of [...active].sort((a, b) => a - b)) {
      if (m.open.has(code)) continue;
      const seg = { code, start: t, end: null };
      m.segments.push(seg);
      m.open.set(code, seg);
      changed = true;
    }
    if (!changed) return;

    // Eski kapanmış aralıkları at
    const cutoff = t - RETAIN_MS;
    let list = m.segments.filter((s) => s.end === null || s.end >= cutoff);
    if (list.length > MAX_SEGMENTS) {
      const drop = new Set(list.filter((s) => s.end !== null).slice(0, list.length - MAX_SEGMENTS));
      list = list.filter((s) => !drop.has(s));
    }
    m.segments = list;
  }

  /** Duruş için arıza kodu; yoksa null. */
  pick(machineId: number, downtimeStart: Date): number | null {
    const list = this.machines.get(machineId)?.segments;
    if (!list?.length) return null;
    const from = downtimeStart.getTime() - this.window.preMs;
    const to = downtimeStart.getTime() + this.window.postMs;
    let activeBefore: number | null = null;
    for (const s of list) {
      if (s.start > to) break;
      if (s.start >= from) return s.code;
      if (activeBefore === null && (s.end === null || s.end >= from)) activeBefore = s.code;
    }
    return activeBefore;
  }

  /** Makine artık izlenmiyorsa belleği bırak. */
  forget(keep: ReadonlySet<number>): void {
    for (const id of this.machines.keys()) {
      if (!keep.has(id)) this.machines.delete(id);
    }
  }
}

/** Makinenin kod listesinden ingestion'ın ihtiyaç duyduğu kısım. */
export interface FaultCodeMap {
  /** `${db}:${bayt*8+bit}` → kod (alarm bitleri) */
  bits: ReadonlyMap<string, number>;
  /** Duruşa sayılmayan kodlar (uyarılar); hiç izlenmez */
  ignored: ReadonlySet<number>;
}

export const EMPTY_FAULT_CODES: FaultCodeMap = { bits: new Map(), ignored: new Set() };

/** "DB10,X3.5" → "10:29" (bit adresi anahtarı); geçersizse null. */
export function bitKeyOfAddress(address: string): string | null {
  const m = /^DB(\d{1,5}),X(\d{1,5})\.([0-7])$/.exec(address.trim().toUpperCase());
  return m ? `${Number(m[1])}:${Number(m[2]) * 8 + Number(m[3])}` : null;
}

/**
 * Bir telemetri örneğindeki aktif kodlar. Örnekte ne sayısal kod ne alarm alanı varsa undefined (bilinmiyor:
 * izlenen durum değişmez). Listede olmayan aktif bitler `unknown`'a eklenir (kod üretmez).
 */
export function activeCodes(
  faultCode: number | undefined,
  alarms: Record<string, number[]> | undefined,
  map: FaultCodeMap,
  unknown?: (bitKey: string) => void,
): number[] | undefined {
  if (faultCode === undefined && alarms === undefined) return undefined;
  const out: number[] = [];
  if (faultCode !== undefined) {
    const c = Number.isFinite(faultCode) ? Math.trunc(faultCode) : 0;
    if (c !== 0 && !map.ignored.has(c)) out.push(c);
  }
  for (const [db, bits] of Object.entries(alarms ?? {})) {
    for (const bit of bits) {
      const key = `${Number(db)}:${bit}`;
      const code = map.bits.get(key);
      if (code === undefined) unknown?.(key);
      else if (!map.ignored.has(code)) out.push(code);
    }
  }
  return out;
}
