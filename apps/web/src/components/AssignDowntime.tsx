// Duruş nedeni atama: büyük dokunmatik düğmeler (operatör tableti), kategoriye göre gruplu.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { dateTime, duration, time } from "../lib/format";
import type { Downtime, DowntimeReason } from "../lib/types";
import { CATEGORY_META } from "./state";
import { Cpu } from "lucide-react";
import { Badge, Button, cn, Dialog, ErrorBox, Input } from "./ui";

/** "PLC kodu 47 — Hava basıncı düşük": duruş için PLC'nin verdiği arıza kodu / alarm (ARCHITECTURE §14.2) */
export function PlcFaultText({ downtime, className }: { downtime: Pick<Downtime, "plc_fault_code" | "plc_fault_text">; className?: string }) {
  if (downtime.plc_fault_code === null) return null;
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-ink-2", className)}>
      <Cpu className="size-3.5 shrink-0 text-muted" aria-hidden />
      <span>PLC kodu <span className="font-mono">{downtime.plc_fault_code}</span>{downtime.plc_fault_text ? ` — ${downtime.plc_fault_text}` : ""}</span>
    </span>
  );
}

/** Nedeni PLC arıza kodundan otomatik atanmış duruş rozeti */
export function PlcBadge({ downtime }: { downtime: Pick<Downtime, "reason_source"> }) {
  return downtime.reason_source === "plc" ? <span title="Neden PLC arıza kodundan otomatik atandı"><Badge tone="accent">PLC</Badge></span> : null;
}

export function useReasons() {
  return useQuery({ queryKey: ["reasons"], queryFn: () => api<DowntimeReason[]>("/api/downtime-reasons"), staleTime: 300_000 });
}

export function AssignDowntimeDialog({ downtime, onClose }: { downtime: Downtime | null; onClose: () => void }) {
  const reasons = useReasons();
  const qc = useQueryClient();
  const [picked, setPicked] = useState<number | null>(null);
  const [note, setNote] = useState("");
  // "Değiştir" ile açıldığında mevcut neden ve not dolu gelir (yalnızca nedeni değiştirmek notu silmesin)
  useEffect(() => {
    setPicked(downtime?.reason_id ?? null);
    setNote(downtime?.note ?? "");
  }, [downtime]);
  const save = useMutation({
    // reason_id null → neden (ve not) kaldırılır; duruş yeniden "Nedeni girilmedi" olur
    mutationFn: (reasonId: number | null) =>
      api(`/api/downtimes/${downtime!.id}`, { method: "PATCH", json: { reason_id: reasonId, note: reasonId === null ? null : note || null } }),
    onSuccess: () => {
      void qc.invalidateQueries();
      onClose();
    },
  });

  const active = (reasons.data ?? []).filter((r) => r.is_active);
  const groups = (["unplanned", "changeover", "planned"] as const).map((c) => ({ c, items: active.filter((r) => r.category === c) }));

  return (
    <Dialog
      open={!!downtime}
      onClose={onClose}
      wide
      title="Duruş nedeni"
      footer={
        <>
          {downtime?.reason_id != null && (
            <Button variant="danger" className="mr-auto" disabled={save.isPending} onClick={() => save.mutate(null)}>
              Nedeni kaldır
            </Button>
          )}
          <Button variant="ghost" onClick={onClose}>
            Vazgeç
          </Button>
          <Button variant="primary" size="lg" disabled={picked === null} loading={save.isPending} onClick={() => save.mutate(picked)}>
            Kaydet
          </Button>
        </>
      }
    >
      {downtime && (
        <p className="mb-4 text-ink-2">
          <span className="font-medium text-ink">{downtime.machine_name}</span> · {dateTime(downtime.start_ts)}–{downtime.open ? "devam ediyor" : time(downtime.end_ts)} ·{" "}
          {duration(downtime.duration_seconds)}
        </p>
      )}
      {downtime && downtime.plc_fault_code !== null && (
        <div className="mb-4 rounded-xl bg-surface-2 p-3">
          <PlcFaultText downtime={downtime} className="text-base text-ink" />
          {downtime.reason_source === "plc" && (
            <p className="mt-1 text-[13px] text-ink-2">Neden bu koddan otomatik atandı ({downtime.reason_name}). Yanlışsa doğru nedeni seçin.</p>
          )}
        </div>
      )}
      {save.error && <ErrorBox error={save.error} />}
      <div className="space-y-4">
        {groups.map(
          (g) =>
            g.items.length > 0 && (
              <div key={g.c}>
                <div className="mb-2 flex items-center gap-1.5 text-[13px] font-medium text-ink-2">
                  <span style={{ color: CATEGORY_META[g.c].color }}>{CATEGORY_META[g.c].icon}</span>
                  {CATEGORY_META[g.c].label}
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {g.items.map((r) => (
                    <button
                      key={r.id}
                      onClick={() => setPicked(r.id)}
                      aria-pressed={picked === r.id}
                      className={cn(
                        "min-h-14 rounded-xl border border-line bg-surface px-3 py-2 text-left font-medium transition-colors hover:bg-surface-2",
                        picked === r.id && "border-accent bg-[color-mix(in_oklab,var(--accent)_10%,var(--surface))] ring-2 ring-accent",
                      )}
                    >
                      {r.name}
                    </button>
                  ))}
                </div>
              </div>
            ),
        )}
        <Input placeholder="Not (isteğe bağlı)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
      </div>
    </Dialog>
  );
}
