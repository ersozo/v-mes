// Makinenin PLC arıza kodu / alarm listesi (ARCHITECTURE §14.2): kod → duruş nedeni eşlemesi.
// Liste ekranda düzenlenir, WinCC alarm listesinden veya V-MES'in Excel çıktısından içe aktarılır, başka makineden
// kopyalanır; kayıt "Kaydet" ile toplu yapılır.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, BellRing, Copy, Download, FileSpreadsheet, History, Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, download } from "../lib/api";
import { duration, num } from "../lib/format";
import type { DowntimeReason, FaultCode, FaultCodeImport, FaultCodeList, HierarchyArea } from "../lib/types";
import { Badge, Button, Card, Dialog, ErrorBox, Input, Segmented, Select, Spinner, Table, cn } from "./ui";

const PAGE = 100;
type Filter = "all" | "unmapped" | "warnings" | "seen";

const same = (a: FaultCode[], b: FaultCode[]) =>
  a.length === b.length && a.every((x, i) => {
    const y = b[i]!;
    return x.code === y.code && x.plc_text === y.plc_text && x.plc_group === y.plc_group && x.bit_address === y.bit_address
      && x.reason_id === y.reason_id && x.counts_as_stop === y.counts_as_stop;
  });

const strip = (c: FaultCode): FaultCode => ({ code: c.code, plc_text: c.plc_text ?? null, plc_group: c.plc_group ?? null,
  bit_address: c.bit_address ?? null, reason_id: c.reason_id ?? null, counts_as_stop: c.counts_as_stop });

export function FaultCodesCard({ machineId, machineCode, data }: { machineId: number; machineCode: string; data: HierarchyArea[] }) {
  const qc = useQueryClient();
  // Düzenleme sırasında arka planda yenilenip taslağı ezmesin
  const list = useQuery({ queryKey: ["fault-codes", machineId], queryFn: () => api<FaultCodeList>(`/api/machines/${machineId}/fault-codes`),
    refetchOnWindowFocus: false, staleTime: Infinity });
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: () => api<DowntimeReason[]>("/api/downtime-reasons"), staleTime: 300_000 });
  const [draft, setDraft] = useState<FaultCode[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [group, setGroup] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const [newCode, setNewCode] = useState("");
  const [dialog, setDialog] = useState<"import" | "copy" | "apply" | null>(null);

  const saved = useMemo(() => (list.data?.codes ?? []).map(strip), [list.data]);
  useEffect(() => setDraft(saved), [saved]);
  const dirty = !same(draft, saved);
  const stats = useMemo(() => new Map((list.data?.codes ?? []).map((c) => [c.code, c])), [list.data]);

  const save = useMutation({
    mutationFn: () => api<FaultCodeList>(`/api/machines/${machineId}/fault-codes`, { method: "PUT", json: { codes: draft } }),
    onSuccess: (r) => qc.setQueryData(["fault-codes", machineId], r),
  });

  const groups = useMemo(() => [...new Set(draft.map((c) => c.plc_group).filter((g): g is string => !!g))].sort(), [draft]);
  const shown = useMemo(() => {
    const needle = q.trim().toLocaleLowerCase("tr");
    return draft.filter((c) => {
      if (filter === "unmapped" && (c.reason_id !== null || !c.counts_as_stop)) return false;
      if (filter === "warnings" && c.counts_as_stop) return false;
      if (filter === "seen" && !stats.get(c.code)?.downtimes) return false;
      if (group && c.plc_group !== group) return false;
      if (needle && !`${c.code} ${c.plc_text ?? ""} ${c.bit_address ?? ""}`.toLocaleLowerCase("tr").includes(needle)) return false;
      return true;
    });
  }, [draft, filter, group, q, stats]);
  useEffect(() => setPage(0), [filter, group, q]);
  const pages = Math.max(1, Math.ceil(shown.length / PAGE));
  const visible = shown.slice(page * PAGE, page * PAGE + PAGE);

  const setRow = (code: number, patch: Partial<FaultCode>) => setDraft((d) => d.map((c) => (c.code === code ? { ...c, ...patch } : c)));
  const addCode = (code: number, text: string | null = null) => {
    if (!code || draft.some((c) => c.code === code)) return;
    setDraft((d) => [...d, { code, plc_text: text, plc_group: null, bit_address: null, reason_id: null, counts_as_stop: true }].sort((a, b) => a.code - b.code));
  };
  const activeReasons = (reasons.data ?? []).filter((r) => r.is_active);
  const mapped = draft.filter((c) => c.reason_id !== null).length;
  const unmapped = draft.filter((c) => c.reason_id === null && c.counts_as_stop).length;
  const warnings = draft.filter((c) => !c.counts_as_stop).length;

  return (
    <Card className="mt-4 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-[15px] font-semibold"><BellRing className="size-4 text-muted" aria-hidden />Arıza kodları ve alarmlar</h2>
          <p className="mt-1 max-w-3xl text-[13px] text-ink-2">
            Makine durduğunda PLC'nin verdiği ilk arıza kodu / alarm, buradaki eşlemeyle duruş nedeni olarak otomatik atanır; operatör değiştirebilir.
            Alarm bitleri için kodun bit adresi ve makinede "Alarm bitleri" rolünde bir tag gerekir.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="ghost" icon={<FileSpreadsheet className="size-4" />} onClick={() => setDialog("import")}>Dosyadan içe aktar</Button>
          <Button size="sm" variant="ghost" icon={<Download className="size-4" />} disabled={!saved.length}
            onClick={() => download(`/api/machines/${machineId}/fault-codes.xlsx`, `${machineCode}-ariza-kodlari.xlsx`)}>Excel'e aktar</Button>
          <Button size="sm" variant="ghost" icon={<Copy className="size-4" />} onClick={() => setDialog("copy")}>Başka makineden kopyala</Button>
          <Button size="sm" variant="ghost" icon={<History className="size-4" />} disabled={dirty || !mapped} title={dirty ? "Önce kaydedin" : undefined}
            onClick={() => setDialog("apply")}>Geçmiş duruşlara uygula</Button>
        </div>
      </div>

      {list.isLoading ? <Spinner /> : list.error ? <ErrorBox error={list.error} onRetry={() => list.refetch()} /> : (
        <>
          {(list.data?.unlisted.length ?? 0) > 0 && (
            <div className="mt-4 rounded-lg border border-line bg-surface-2 p-3 text-[13px]">
              <p className="flex items-center gap-2 font-medium"><AlertTriangle className="size-4 text-[var(--status-warning)]" />Duruşlarda görülen ama listede olmayan kodlar (son 30 gün)</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {list.data!.unlisted.map((u) => (
                  <button key={u.code} className="rounded-md border border-line bg-surface px-2 py-1 hover:bg-surface-2" onClick={() => addCode(u.code)}
                    disabled={draft.some((c) => c.code === u.code)} title="Listeye ekle">
                    <span className="font-mono">{u.code}</span> · {u.downtimes} duruş, {duration(u.total_seconds)} <Plus className="inline size-3.5" />
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-3 text-[13px]">
            <Segmented size="sm" label="Süzgeç" value={filter} onChange={setFilter} options={[
              { value: "all", label: `Tümü (${num(draft.length)})` },
              { value: "unmapped", label: `Eşlenmemiş (${num(unmapped)})` },
              { value: "warnings", label: `Uyarı (${num(warnings)})` },
              { value: "seen", label: "Duruşta görülen" },
            ]} />
            {groups.length > 1 && (
              <Select aria-label="Grup" className="h-8 w-44" value={group} onChange={(e) => setGroup(e.target.value)}>
                <option value="">Tüm gruplar</option>
                {groups.map((g) => <option key={g} value={g}>{g}</option>)}
              </Select>
            )}
            <Input aria-label="Ara" placeholder="Kod, metin veya adres ara" className="h-8 w-64" value={q} onChange={(e) => setQ(e.target.value)} />
            <span className="text-muted">{num(mapped)} kod bir nedene bağlı</span>
          </div>

          {draft.length === 0 ? (
            <p className="mt-4 text-[13px] text-muted">Henüz kod yok. WinCC alarm listesini (HMI alarms → Discrete alarms → dışa aktar) içe aktarın veya kod ekleyin.</p>
          ) : (
            <div className="mt-3 max-h-[60vh] overflow-auto rounded-lg border border-line">
              <Table>
                <thead className="sticky top-0 z-10 bg-surface">
                  <tr><th>Kod</th><th>Metin</th><th>Grup</th><th>Bit adresi</th><th>Duruş nedeni</th><th title="Hayır: uyarı; duruş nedeni olarak seçilmez">Duruşa sayılır</th><th title="Son 30 gün: duruş / nedeni boş">30 gün</th><th /></tr>
                </thead>
                <tbody>
                  {visible.map((c) => {
                    const st = stats.get(c.code);
                    return (
                      <tr key={c.code} className={cn("align-top", !c.counts_as_stop && "text-muted")}>
                        <td className="pt-3.5 font-mono">{c.code}</td>
                        <td className="min-w-[280px]"><Input className="h-8" aria-label={`${c.code} metni`} value={c.plc_text ?? ""} maxLength={400}
                          onChange={(e) => setRow(c.code, { plc_text: e.target.value || null })} /></td>
                        <td><Input className="h-8 w-32" aria-label={`${c.code} grubu`} value={c.plc_group ?? ""} maxLength={64}
                          onChange={(e) => setRow(c.code, { plc_group: e.target.value || null })} /></td>
                        <td><Input className="h-8 w-32 font-mono" aria-label={`${c.code} bit adresi`} placeholder="—" value={c.bit_address ?? ""}
                          onChange={(e) => setRow(c.code, { bit_address: e.target.value.toUpperCase() || null })} /></td>
                        <td>
                          <Select className="h-8 w-48" aria-label={`${c.code} duruş nedeni`} value={c.reason_id ?? ""} disabled={!c.counts_as_stop}
                            onChange={(e) => setRow(c.code, { reason_id: Number(e.target.value) || null })}>
                            <option value="">— eşlenmemiş —</option>
                            {activeReasons.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                            {c.reason_id !== null && !activeReasons.some((r) => r.id === c.reason_id) && <option value={c.reason_id}>(pasif neden)</option>}
                          </Select>
                        </td>
                        <td className="pt-3"><input type="checkbox" className="size-4 accent-[var(--accent)]" checked={c.counts_as_stop}
                          aria-label={`${c.code} duruşa sayılır`} onChange={(e) => setRow(c.code, { counts_as_stop: e.target.checked })} /></td>
                        <td className="whitespace-nowrap pt-3.5 text-muted">
                          {st?.downtimes ? <span className="inline-flex items-center gap-1.5">{st.downtimes}{st.unassigned ? <Badge tone="warning">{st.unassigned} boş</Badge> : null}</span> : "—"}
                        </td>
                        <td>
                          <button className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-danger" aria-label={`${c.code} kodunu sil`}
                            onClick={() => setDraft((d) => d.filter((x) => x.code !== c.code))}><Trash2 className="size-4" /></button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </div>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Input aria-label="Yeni kod" inputMode="numeric" placeholder="Kod" className="h-8 w-24" value={newCode}
              onChange={(e) => setNewCode(e.target.value.replace(/[^\d-]/g, ""))} />
            <Button size="sm" variant="ghost" icon={<Plus className="size-4" />} disabled={!Number(newCode) || draft.some((c) => c.code === Number(newCode))}
              onClick={() => { addCode(Number(newCode)); setNewCode(""); }}>Kod ekle</Button>
            {pages > 1 && (
              <span className="flex items-center gap-2 text-[13px] text-muted">
                <Button size="sm" variant="ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</Button>
                {page * PAGE + 1}–{Math.min(shown.length, (page + 1) * PAGE)} / {num(shown.length)}
                <Button size="sm" variant="ghost" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>›</Button>
              </span>
            )}
            <span className="flex-1" />
            {save.error && <ErrorBox error={save.error} />}
            {dirty && <Button size="sm" variant="ghost" onClick={() => setDraft(saved)}>Değişiklikleri geri al</Button>}
            <Button size="sm" variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button>
          </div>
        </>
      )}

      <ImportCodesDialog open={dialog === "import"} machineId={machineId} onClose={() => setDialog(null)}
        onApply={(codes) => { setDraft(codes.map(strip)); setDialog(null); }} />
      <CopyCodesDialog open={dialog === "copy"} excludeId={machineId} data={data} onClose={() => setDialog(null)}
        onPick={(codes) => { setDraft(codes.map(strip)); setDialog(null); }} />
      <ApplyDialog open={dialog === "apply"} machineId={machineId} onClose={() => setDialog(null)}
        onDone={() => qc.invalidateQueries({ queryKey: ["fault-codes", machineId] })} />
    </Card>
  );
}

function ImportCodesDialog({ open, machineId, onClose, onApply }: { open: boolean; machineId: number; onClose: () => void; onApply: (codes: FaultCode[]) => void }) {
  const [source, setSource] = useState<"file" | "paste">("file");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const parse = useMutation({
    mutationFn: () => {
      const fd = new FormData();
      if (source === "file" && file) fd.append("file", file);
      if (source === "paste") fd.append("text", text);
      return api<FaultCodeImport>(`/api/machines/${machineId}/fault-codes/import`, { method: "POST", body: fd });
    },
  });
  const r = parse.data;
  return (
    <Dialog open={open} onClose={onClose} title="Arıza kodlarını içe aktar" wide
      footer={<><Button variant="ghost" onClick={onClose}>Vazgeç</Button>
        <Button variant="primary" disabled={!r || r.summary.added + r.summary.updated === 0} onClick={() => r && onApply(r.codes)}>Listeye uygula</Button></>}>
      <div className="space-y-4 text-[13px]">
        <p className="text-ink-2">
          WinCC'de <b>HMI alarms → Discrete alarms</b> listesini dışa aktarın (.xlsx) veya V-MES'in Excel çıktısını düzenleyip yükleyin.
          Sütunlar başlıktan tanınır: <span className="font-mono">ID/Kod, Alarm text/Metin, Class/Grup, Trigger tag + Trigger bit veya Bit adresi, Duruş nedeni, Duruşa sayılır</span>.
          Metni boş satırlar atlanır; mevcut kodların nedeni yalnızca dosyada neden doluysa değişir; dosyada olmayan kodlar silinmez.
        </p>
        <Segmented label="Kaynak" value={source} onChange={setSource} options={[{ value: "file", label: "Dosya (Excel, CSV)" }, { value: "paste", label: "Excel'den yapıştır" }]} />
        {source === "file" ? (
          <label className="flex cursor-pointer items-center gap-3 rounded-lg border border-dashed border-line p-4 hover:bg-surface-2">
            <FileSpreadsheet className="size-6 text-muted" aria-hidden />
            <span className="flex-1 text-ink-2">{file ? file.name : "Alarm listesini (.xlsx, .csv) veya V-MES makine dosyasını (.json) seçin"}</span>
            <input type="file" accept=".xlsx,.xlsm,.csv,.txt,.json" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
        ) : (
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={6} placeholder="Başlık satırıyla birlikte hücreleri kopyalayıp yapıştırın"
            className="w-full rounded-lg border border-line bg-surface p-3 font-mono text-[12px] text-ink focus:border-accent focus:outline-none" />
        )}
        <Button loading={parse.isPending} disabled={source === "file" ? !file : !text.trim()} onClick={() => parse.mutate()}>Oku</Button>
        {parse.error && <ErrorBox error={parse.error} />}
        {r && (
          <div className="space-y-2">
            <p className="text-ink">
              <b>{num(r.summary.added)}</b> yeni, <b>{num(r.summary.updated)}</b> güncellenen, {num(r.summary.unchanged)} aynı kod;
              {" "}{num(r.summary.skipped)} metinsiz satır atlandı. Liste sonrası: {num(r.summary.total)} kod
              {r.summary.without_bit > 0 && <>, {num(r.summary.without_bit)} kodun bit adresi yok</>}.
            </p>
            <ul className="max-h-48 space-y-1 overflow-y-auto">
              {r.warnings.map((w) => <li key={w} className="flex gap-2 text-ink-2"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-[var(--status-warning)]" />{w}</li>)}
            </ul>
            <p className="text-muted">"Listeye uygula" kodları ekrandaki listeye koyar; kalıcı olması için ardından <b>Kaydet</b>'e basın.</p>
          </div>
        )}
      </div>
    </Dialog>
  );
}

function CopyCodesDialog({ open, excludeId, data, onClose, onPick }: { open: boolean; excludeId: number; data: HierarchyArea[]; onClose: () => void; onPick: (codes: FaultCode[]) => void }) {
  const machines = data.flatMap((a) => a.lines.flatMap((l) => l.machines.map((m) => ({ ...m, where: `${a.name} / ${l.name}` })))).filter((m) => m.id !== excludeId);
  const [sourceId, setSourceId] = useState<number | null>(null);
  const src = useQuery({ queryKey: ["fault-codes", sourceId], enabled: open && sourceId !== null, queryFn: () => api<FaultCodeList>(`/api/machines/${sourceId}/fault-codes`) });
  const n = src.data?.codes.length ?? 0;
  return (
    <Dialog open={open} onClose={onClose} title="Arıza kodlarını başka makineden kopyala"
      footer={<><Button variant="ghost" onClick={onClose}>Vazgeç</Button><Button variant="primary" disabled={!n} onClick={() => src.data && onPick(src.data.codes)}>Kopyala</Button></>}>
      <p className="mb-3 text-[13px] text-ink-2">Aynı PLC/HMI programını kullanan makineler için: kodlar, metinler, bit adresleri ve neden eşlemeleri mevcut listenin yerine geçer. Kaydetmeden önce gözden geçirin.</p>
      <Select aria-label="Kaynak makine" value={sourceId ?? ""} onChange={(e) => setSourceId(Number(e.target.value) || null)}>
        <option value="">Kaynak makine seçin…</option>
        {machines.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.code}) — {m.where}</option>)}
      </Select>
      {src.isLoading && sourceId !== null && <Spinner />}
      {src.data && <p className="mt-3 text-[13px] text-ink-2">{n ? `${num(n)} kod, ${num(src.data.codes.filter((c) => c.reason_id !== null).length)} tanesi bir nedene bağlı.` : "Bu makinenin kod listesi boş."}</p>}
    </Dialog>
  );
}

function ApplyDialog({ open, machineId, onClose, onDone }: { open: boolean; machineId: number; onClose: () => void; onDone: () => void }) {
  const [days, setDays] = useState<"1" | "7" | "30" | "90">("7");
  const apply = useMutation({
    mutationFn: () => api<{ updated: number }>(`/api/machines/${machineId}/fault-codes/apply`, { method: "POST", json: { days: Number(days) } }),
    onSuccess: onDone,
  });
  const { reset } = apply;
  useEffect(() => { if (open) reset(); }, [open, reset]);
  return (
    <Dialog open={open} onClose={onClose} title="Eşlemeyi geçmiş duruşlara uygula"
      footer={<><Button variant="ghost" onClick={onClose}>Kapat</Button>
        <Button variant="primary" loading={apply.isPending} disabled={apply.isSuccess} onClick={() => apply.mutate()}>Uygula</Button></>}>
      <div className="space-y-3 text-[13px]">
        <p className="text-ink-2">PLC kodu kayıtlı, <b>nedeni boş</b> duruşlara listedeki neden yazılır (kaynak: PLC). Nedeni dolu duruşlara ve duruşa sayılmayan kodlara dokunulmaz.</p>
        <Segmented label="Dönem" value={days} onChange={setDays} options={[{ value: "1", label: "Son 1 gün" }, { value: "7", label: "7 gün" }, { value: "30", label: "30 gün" }, { value: "90", label: "90 gün" }]} />
        {apply.error && <ErrorBox error={apply.error} />}
        {apply.data && <p className="text-ink"><b>{num(apply.data.updated)}</b> duruşa neden atandı.</p>}
      </div>
    </Dialog>
  );
}
