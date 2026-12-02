// Canlı panelde gösterilecek birimleri seçme penceresi: fabrika → alan → hat → makine, üç durumlu onay kutuları.
import { useEffect, useRef, useState } from "react";
import { allMachineIds, normalizeScope, resolveScope, type ScopeSite } from "../lib/dashboard-scope";
import { Button, cn, Dialog } from "./ui";

/** Üç durumlu onay kutusu: tamamı / bir kısmı (indeterminate) / hiçbiri seçili. */
function TriCheck({ ids, sel, onToggle, label, count, className }: { ids: number[]; sel: Set<number>; onToggle: (ids: number[], on: boolean) => void; label: string; count?: boolean; className?: string }) {
  const n = ids.filter((id) => sel.has(id)).length;
  const all = n === ids.length && n > 0;
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = n > 0 && !all;
  }, [n, all]);
  return (
    <label className={cn("flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 hover:bg-surface-2", className)}>
      <input ref={ref} type="checkbox" checked={all} onChange={() => onToggle(ids, !all)} className="size-4 shrink-0 accent-[var(--accent)]" />
      <span className="min-w-0 truncate">{label}</span>
      {count && (
        <span className="ml-auto shrink-0 text-[12px] text-muted tabular">
          {n}/{ids.length}
        </span>
      )}
    </label>
  );
}

export function ScopeDialog({ open, onClose, tree, value, onApply }: { open: boolean; onClose: () => void; tree: ScopeSite[]; value: string[]; onApply: (keys: string[]) => void }) {
  const all = allMachineIds(tree);
  const [sel, setSel] = useState<Set<number>>(new Set());
  // Pencere her açılışta mevcut seçimle başlar (seçim yoksa her şey işaretli)
  useEffect(() => {
    if (open) setSel(resolveScope(tree, value) ?? new Set(allMachineIds(tree)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const toggle = (ids: number[], on: boolean) =>
    setSel((prev) => {
      const next = new Set(prev);
      for (const id of ids) if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const multiSite = tree.length > 1;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Panelde gösterilecek birimler"
      footer={
        <div className="flex w-full flex-wrap items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => setSel(new Set(all))}>Tümünü seç</Button>
          <Button size="sm" variant="ghost" onClick={() => setSel(new Set())}>Temizle</Button>
          <span className="text-[12px] text-muted tabular">{sel.size}/{all.length} makine</span>
          <span className="ml-auto" />
          <Button size="sm" onClick={onClose}>Vazgeç</Button>
          <Button
            size="sm"
            variant="primary"
            disabled={sel.size === 0}
            title={sel.size === 0 ? "En az bir makine seçin" : undefined}
            onClick={() => {
              onApply(normalizeScope(tree, sel));
              onClose();
            }}
          >
            Uygula
          </Button>
        </div>
      }
    >
      <p className="mb-3 text-[13px] text-ink-2">
        Seçim yalnızca sizin panel görünümünüzü değiştirir. Bir birimin tamamını seçerseniz oraya sonradan eklenen makineler de görünür.
      </p>
      <div className="space-y-3 text-[14px]">
        {tree.map((s) => {
          const sIds = s.areas.flatMap((a) => a.lines.flatMap((l) => l.machines.map((m) => m.id)));
          return (
            <div key={s.id}>
              {multiSite && <TriCheck ids={sIds} sel={sel} onToggle={toggle} label={s.name} count className="font-semibold" />}
              <div className={cn("space-y-2", multiSite && "ml-5")}>
                {s.areas.map((a) => {
                  const aIds = a.lines.flatMap((l) => l.machines.map((m) => m.id));
                  return (
                    <div key={a.id}>
                      <TriCheck ids={aIds} sel={sel} onToggle={toggle} label={a.name} count className="font-medium" />
                      <div className="ml-5">
                        {a.lines.map((l) =>
                          // Tekil makine: hat seviyesi gösterilmez
                          l.standalone ? (
                            l.machines.map((m) => <TriCheck key={m.id} ids={[m.id]} sel={sel} onToggle={toggle} label={`${m.name} · ${m.code}`} className="text-ink-2" />)
                          ) : (
                            <div key={l.id}>
                              <TriCheck ids={l.machines.map((m) => m.id)} sel={sel} onToggle={toggle} label={l.name} count />
                              <div className="ml-5">
                                {l.machines.map((m) => (
                                  <TriCheck key={m.id} ids={[m.id]} sel={sel} onToggle={toggle} label={`${m.name} · ${m.code}`} className="text-ink-2" />
                                ))}
                              </div>
                            </div>
                          ),
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </Dialog>
  );
}
