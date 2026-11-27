// PLC arıza kodu takibi ve duruş için kod seçimi (ARCHITECTURE §14.2).
//
// Saf mantık; I/O yapmaz. Makine başına "fault_code" tag'inin değişimleri (edge zaman damgasıyla) kısa bir süre
// bellekte tutulur. Duruş kaydı, duruş başladıktan min_downtime_seconds sonra açıldığı için kod o ana kadar
// okunmuş olur; kayıt nedeniyle birlikte açılır.
//
// Kod seçimi (ilk sinyal ilkesi), pencere = [başlangıç − pre, başlangıç + post]:
//   1. Pencere içinde başlayan sıfır dışı kodlardan ilki (arıza duruşa yol açar: çoğu zaman birkaç saniye önce
//      veya hemen sonra gelir). Sonradan gelen kodlar (ikincil alarmlar) nedeni değiştirmez.
//   2. Yoksa pencereden önce başlamış ve duruş anında (pre toleransıyla) hâlâ aktif olan ilk kod (ör. makine
//      arızadan sonra çevrimi bitirip durdu).
//   Pencereden önce başlayıp hâlâ süren bir kod (makine çalışırken de duran uyarı/durum kodu) pencere içinde
//   yeni bir kod başlamışsa ona üstün gelmez.

export interface FaultWindow {
  preMs: number;
  postMs: number;
}

/** Sıfır dışı bir kodun aktif olduğu aralık. end = null → hâlâ aktif. */
interface Segment {
  code: number;
  start: number;
  end: number | null;
}

/** Bu süreden eski, kapanmış aralıklar atılır (duruş kaydı en geç min_downtime + post sonra açılır). */
const RETAIN_MS = 15 * 60_000;
/** Kod çok sık değişirse bellek sınırı (makine başına). */
const MAX_SEGMENTS = 500;

export class FaultTracker {
  private readonly segments = new Map<number, Segment[]>();
  private readonly lastTs = new Map<number, number>();

  constructor(private window: FaultWindow) {}

  updateWindow(window: FaultWindow): void {
    this.window = window;
  }

  /** fault_code tag'inin bir okuması. Değer tamsayıya çevrilir; 0 (veya geçersiz) = arıza yok. */
  observe(machineId: number, ts: Date, value: number): void {
    const t = ts.getTime();
    const last = this.lastTs.get(machineId);
    if (last !== undefined && t < last) return; // sıra dışı örnek
    this.lastTs.set(machineId, t);

    const code = Number.isFinite(value) ? Math.trunc(value) : 0;
    let list = this.segments.get(machineId);
    if (!list) {
      list = [];
      this.segments.set(machineId, list);
    }
    const open = list.at(-1)?.end === null ? list.at(-1)! : null;
    if (open && open.code === code) return;
    if (open) open.end = t;
    if (code !== 0) list.push({ code, start: t, end: null });

    // Eski kapanmış aralıkları at
    const cutoff = t - RETAIN_MS;
    let drop = 0;
    while (drop < list.length && list[drop]!.end !== null && list[drop]!.end! < cutoff) drop++;
    if (list.length - drop > MAX_SEGMENTS) drop = list.length - MAX_SEGMENTS;
    if (drop) list.splice(0, drop);
  }

  /** Duruş için arıza kodu; yoksa null. */
  pick(machineId: number, downtimeStart: Date): number | null {
    const list = this.segments.get(machineId);
    if (!list?.length) return null;
    const from = downtimeStart.getTime() - this.window.preMs;
    const to = downtimeStart.getTime() + this.window.postMs;
    let activeBefore: number | null = null;
    for (const s of list) { // aralıklar başlangıca göre sıralı
      if (s.start > to) break;
      if (s.start >= from) return s.code;
      if (activeBefore === null && (s.end === null || s.end >= from)) activeBefore = s.code;
    }
    return activeBefore;
  }

  /** Makine artık izlenmiyorsa belleği bırak. */
  forget(keep: ReadonlySet<number>): void {
    for (const id of this.segments.keys()) {
      if (!keep.has(id)) {
        this.segments.delete(id);
        this.lastTs.delete(id);
      }
    }
  }
}
