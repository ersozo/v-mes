// Zaman ekseninde pencereyle odaklanma: sürükleyerek pencere seçme, Ctrl/⌘ + tekerlek (trackpad kıstırma) ile imleç
// odaklı yakınlaştırma, yakınken Shift + tekerlek (trackpad yatay kaydırma) ile kaydırma, çift tıklama ile sıfırlama.
// Görünüm kontrollü (sayfadaki kartlar ortak pencereyi paylaşır) veya kontrolsüz (kart kendi penceresini tutar) olabilir.
import { ZoomOut } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { time } from "../lib/format";

export interface TimeRange {
  from: number;
  to: number;
}

/** Yakınlaştırmada en dar görünüm. */
const MIN_VIEW_MS = 60_000;
/** Bu kadar pikselden kısa sürükleme tıklama sayılır (ör. duruşa tıklayıp neden atama bozulmasın). */
const DRAG_PX = 5;

/** Eksen adımları (sn, dk, sa): aralığa en fazla `max` etiket sığacak en küçük adım seçilir. */
const TICK_STEPS = [
  ...[1, 2, 5, 10, 15, 30].map((x) => x * 1000),
  ...[1, 2, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440].map((m) => m * 60_000),
];

/** Yuvarlak zaman anlarına hizalı eksen etiketleri. Saat ve üstü adımlar fabrika saat dilimine göre hizalanmaz (UTC). */
export function timeTicks(start: number, end: number, max = 8): { ticks: number[]; step: number } {
  const span = Math.max(1, end - start);
  const step = TICK_STEPS.find((s) => span / s <= max) ?? Math.ceil(span / max / 86_400_000) * 86_400_000;
  const ticks: number[] = [];
  for (let t = Math.ceil(start / step) * step; t <= end; t += step) ticks.push(t);
  return { ticks, step };
}

export interface TimeZoom {
  /** Görünen aralık (yakın değilken `base`). */
  start: number;
  end: number;
  span: number;
  zoomed: boolean;
  /** Sürükleme sırasındaki seçim, zaman sütunu içinde 0–1. */
  sel: { a: number; b: number } | null;
  reset: () => void;
  /** Tekerlek olaylarını dinleyen kap (kartın grafik alanı). */
  hostRef: (el: HTMLElement | null) => void;
  /** Çizim alanını tam kaplayan öğe: piksel ↔ zaman dönüşümü bunun genişliğine göre yapılır. */
  trackRef: React.RefObject<HTMLDivElement | null>;
  /** Kap üzerine: sürükle-seç, çift tıklamada sıfırlama, sürükleme sonrası tıklamayı yutma. */
  handlers: {
    onPointerDown: (e: React.PointerEvent) => void;
    onDoubleClick: (e: React.MouseEvent) => void;
    onClickCapture: (e: React.MouseEvent) => void;
  };
}

export function useTimeZoom({
  base,
  bounds = base,
  view: controlled,
  onViewChange,
  onInteract,
}: {
  /** Yakın değilken gösterilen aralık. */
  base: TimeRange;
  /** Yakınlaştırma/kaydırmanın gidebileceği sınırlar (varsayılan `base`). */
  bounds?: TimeRange;
  /** Verilirse kontrollü: görünüm dışarıda tutulur (undefined = kontrolsüz). */
  view?: TimeRange | null;
  onViewChange?: (v: TimeRange | null) => void;
  /** Sürükleme/tekerlek başladığında (ör. ipucunu kapatmak için). */
  onInteract?: () => void;
}): TimeZoom {
  const [own, setOwn] = useState<TimeRange | null>(null);
  const isControlled = controlled !== undefined;
  const view = isControlled ? controlled : own;
  const setView = (v: TimeRange | null) => (isControlled ? onViewChange?.(v) : setOwn(v));

  const start = view ? Math.max(bounds.from, view.from) : base.from;
  const end = view ? Math.min(bounds.to, view.to) : base.to;
  const span = Math.max(1, end - start);

  const applyView = (from: number, to: number) => {
    const full = Math.max(1, bounds.to - bounds.from);
    const s = Math.min(full, Math.max(MIN_VIEW_MS, to - from));
    const f = Math.min(Math.max(bounds.from, from), bounds.to - s);
    // Varsayılan görünümü (veya daha fazlasını) kapsayan pencere = varsayılana dönüş, sınırlar varsayılanla aynıysa
    const sameAsBase = bounds.from === base.from && bounds.to === base.to;
    const next = sameAsBase && f <= base.from && f + s >= base.to ? null : { from: f, to: f + s };
    // Fiilen değişmeyen görünüm (ör. kenara dayanmışken kaydırma) yeniden çizim tetiklemesin
    const eps = s / 2000;
    if (next && view && Math.abs(next.from - view.from) < eps && Math.abs(next.to - view.to) < eps) return;
    if (!next && !view) return;
    setView(next);
  };

  const trackRef = useRef<HTMLDivElement | null>(null);
  const [host, setHost] = useState<HTMLElement | null>(null);
  const [sel, setSel] = useState<{ a: number; b: number } | null>(null);
  const dragged = useRef(false);

  const frac = (clientX: number) => {
    const r = trackRef.current!.getBoundingClientRect();
    return Math.min(1, Math.max(0, (clientX - r.left) / r.width));
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0 || !trackRef.current) return;
    const r = trackRef.current.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right) return; // eksen etiketleri vb.
    const x0 = e.clientX;
    const a = frac(x0);
    const vs = start;
    const vspan = span;
    dragged.current = false;
    const move = (ev: PointerEvent) => {
      if (!dragged.current && Math.abs(ev.clientX - x0) < DRAG_PX) return;
      if (!dragged.current) onInteract?.();
      dragged.current = true;
      setSel({ a, b: frac(ev.clientX) });
    };
    const up = (ev: PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      setSel(null);
      if (!dragged.current) return;
      const b = frac(ev.clientX);
      applyView(vs + Math.min(a, b) * vspan, vs + Math.max(a, b) * vspan);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  // Tekerlek: React onWheel pasif olduğundan sayfa kaydırmasını engellemek için yerel dinleyici.
  // Ctrl/⌘ ile yakınlaştırma; yakınken Shift + tekerlek veya yatay kaydırma görünümü kaydırır. Bunların dışında
  // tekerlek sayfayı kaydırır; yakın değilken yatay kaydırmaya dokunulmaz (tarayıcının geri/ileri hareketi bozulmasın).
  const latest = useRef({ start, span, zoomed: view !== null, applyView, onInteract });
  latest.current = { start, span, zoomed: view !== null, applyView, onInteract };
  useEffect(() => {
    if (!host) return;
    // Bir kare içinde gelen olaylar (trackpad kare başına çok sayıda gönderir) tek görünüm güncellemesinde birleşir:
    // yeniden çizim pahalı (canlı sayfadaki tüm grafikler), olay başına çizmek akıcılığı bozar.
    let pending: { start: number; span: number } | null = null;
    let frame = 0;
    const flush = () => {
      frame = 0;
      if (pending) latest.current.applyView(pending.start, pending.start + pending.span);
      pending = null;
    };
    const onWheel = (e: WheelEvent) => {
      if (!trackRef.current) return;
      const r = trackRef.current.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right) return;
      const w = latest.current;
      const px = (d: number) => (e.deltaMode === 1 ? d * 16 : e.deltaMode === 2 ? d * r.width : d);
      const cur = pending ?? { start: w.start, span: w.span };
      if (!(e.ctrlKey || e.metaKey)) {
        // Shift ile dikey tekerlek de yatay sayılır (bazı tarayıcılar zaten deltaX'e çevirir)
        const horizontal = Math.abs(e.deltaX) > Math.abs(e.deltaY);
        if (!w.zoomed || !(e.shiftKey || horizontal)) return;
        e.preventDefault();
        pending = { start: cur.start + (px(horizontal ? e.deltaX : e.deltaY) / r.width) * cur.span, span: cur.span };
      } else {
        e.preventDefault();
        const f = (e.clientX - r.left) / r.width;
        const anchor = cur.start + f * cur.span;
        const next = cur.span * Math.exp(Math.max(-50, Math.min(50, px(e.deltaY))) * 0.01);
        pending = { start: anchor - f * next, span: next };
      }
      w.onInteract?.();
      if (!frame) frame = requestAnimationFrame(flush);
    };
    host.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      host.removeEventListener("wheel", onWheel);
      cancelAnimationFrame(frame);
    };
  }, [host]);

  return {
    start,
    end,
    span,
    zoomed: view !== null,
    sel,
    reset: () => setView(null),
    hostRef: setHost,
    trackRef,
    handlers: {
      onPointerDown,
      onDoubleClick: (e) => {
        const r = trackRef.current?.getBoundingClientRect();
        if (r && e.clientX >= r.left && e.clientX <= r.right) setView(null);
      },
      onClickCapture: (e) => {
        if (dragged.current) {
          e.stopPropagation();
          dragged.current = false;
        }
      },
    },
  };
}

/** Seçim dikdörtgeni (`trackRef` öğesinin içine). */
export function ZoomSelection({ sel }: { sel: TimeZoom["sel"] }) {
  if (!sel) return null;
  return (
    <div
      className="absolute -inset-y-1 rounded-sm border border-accent bg-accent/15"
      style={{ left: `${Math.min(sel.a, sel.b) * 100}%`, width: `${Math.abs(sel.b - sel.a) * 100}%` }}
    />
  );
}

/** Yakınken görünen aralık + "Tümünü göster"; değilken kısa kullanım ipucu. */
export function ZoomBar({ zoom, note }: { zoom: TimeZoom; note?: string }) {
  return (
    <div className="flex h-6 items-center justify-end gap-2 text-[11px] text-muted">
      {zoom.zoomed ? (
        <>
          <span>Kaydırmak için Shift + tekerlek</span>
          {note && <span>· {note}</span>}
          <span className="tabular">
            {time(new Date(zoom.start).toISOString())}–{time(new Date(zoom.end).toISOString())}
          </span>
          <ZoomReset zoom={zoom} />
        </>
      ) : (
        <span>Yakınlaştırmak için sürükleyin · Ctrl/⌘ + tekerlek</span>
      )}
    </div>
  );
}

export function ZoomReset({ zoom }: { zoom: TimeZoom }) {
  return (
    <button
      type="button"
      className="flex items-center gap-1 rounded border border-line px-1.5 py-0.5 text-[11px] text-ink-2 hover:bg-surface-2"
      onClick={zoom.reset}
    >
      <ZoomOut className="size-3" /> Tümünü göster
    </button>
  );
}
