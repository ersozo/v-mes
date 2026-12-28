import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, Undo2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { SitePicker, useSiteParam } from "../components/SitePicker";
import { CategoryTag, REASON_COLORS, reasonColor } from "../components/state";
import { TanimDosyasi } from "../components/TanimDosyasi";
import { Badge, Button, Card, Checkbox, cn, Dialog, ErrorBox, Field, Input, PageHeader, Segmented, Select, Spinner, Table } from "../components/ui";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { dayText, todayLocal } from "../lib/format";
import type { DowntimeReason, HierarchyArea, PlannedStop, PlantSettings, Product, Rate, ReasonColor, Shift, ShiftVersion, WorkPattern } from "../lib/types";
import { useUrlState } from "../lib/url-state";

type Tab = "products" | "shifts" | "reasons" | "settings" | "file";

export function DefinitionsPage() {
  const { user } = useAuth();
  const admin = can(user, "admin");
  const [rawTab, setTab] = useUrlState<Tab>("tab", "products");
  const tab = rawTab === "file" && !admin ? "products" : rawTab;
  return (
    <div className="mx-auto max-w-[1200px]">
      <PageHeader
        title="Tanımlar"
        actions={
          <Segmented label="Bölüm" value={tab} onChange={setTab} options={[
            { value: "products", label: "Ürünler" },
            { value: "shifts", label: "Vardiyalar" },
            { value: "reasons", label: "Duruş nedenleri" },
            { value: "settings", label: "Fabrika ayarları" },
            ...(admin ? [{ value: "file" as const, label: "Tanım dosyası" }] : []),
          ]} />
        }
      />
      {tab === "products" ? <Products /> : tab === "shifts" ? <Shifts /> : tab === "reasons" ? <Reasons /> : tab === "file" ? <TanimDosyasi /> : <Settings />}
    </div>
  );
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => void qc.invalidateQueries();
}

// --- Ürünler ve çevrim süreleri ---------------------------------------------------

function Products() {
  const products = useQuery({ queryKey: ["products"], queryFn: () => api<Product[]>("/api/products") });
  const [edit, setEdit] = useState<Product | "new" | null>(null);
  return (
    <Card>
      <div className="flex items-center justify-between p-4">
        <p className="text-ink-2">Performans hesabı, ürünün her makinedeki ideal çevrim süresini kullanır.</p>
        <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEdit("new")}>Ürün ekle</Button>
      </div>
      {products.isLoading ? <Spinner /> : (
        <Table>
          <thead><tr><th>Kod</th><th>Ad</th><th>Durum</th><th /></tr></thead>
          <tbody>
            {(products.data ?? []).map((p) => (
              <tr key={p.id}>
                <td className="font-mono">{p.code}</td>
                <td className="font-medium">{p.name}</td>
                <td>{p.is_active ? <Badge tone="good">Aktif</Badge> : <Badge>Pasif</Badge>}</td>
                <td className="text-right"><Button size="sm" onClick={() => setEdit(p)}>Düzenle</Button></td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <ProductDialog product={edit} onClose={() => setEdit(null)} />
    </Card>
  );
}

function ProductDialog({ product, onClose }: { product: Product | "new" | null; onClose: () => void }) {
  const isNew = product === "new";
  const p = product && product !== "new" ? product : null;
  const invalidate = useInvalidate();
  const hierarchy = useQuery({ queryKey: ["hierarchy"], queryFn: () => api<HierarchyArea[]>("/api/hierarchy"), enabled: !!product });
  const rates = useQuery({ queryKey: ["rates", p?.id], queryFn: () => api<Rate[]>(`/api/products/${p!.id}/rates`), enabled: !!p });
  const machines = (hierarchy.data ?? []).flatMap((a) => a.lines.flatMap((l) => l.machines));
  const [form, setForm] = useState({ code: "", name: "", is_active: true });
  const [cycles, setCycles] = useState<Record<number, string>>({});

  useEffect(() => {
    setForm({ code: p?.code ?? "", name: p?.name ?? "", is_active: p?.is_active ?? true });
  }, [product]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setCycles(Object.fromEntries((rates.data ?? []).map((r) => [r.machine_id, String(r.ideal_cycle_seconds)])));
  }, [rates.data]);

  const save = useMutation({
    mutationFn: async () => {
      const saved = isNew
        ? await api<Product>("/api/products", { method: "POST", json: form })
        : await api<Product>(`/api/products/${p!.id}`, { method: "PATCH", json: { name: form.name, is_active: form.is_active } });
      const body = Object.entries(cycles).filter(([, v]) => v && Number(v) > 0).map(([m, v]) => ({ machine_id: Number(m), ideal_cycle_seconds: Number(v.replace(",", ".")) }));
      await api(`/api/products/${saved.id}/rates`, { method: "PUT", json: body });
    },
    onSuccess: () => {
      invalidate();
      onClose();
    },
  });

  return (
    <Dialog open={!!product} onClose={onClose} title={isNew ? "Yeni ürün" : `Ürün: ${p?.name ?? ""}`} wide
      footer={<><Button variant="ghost" onClick={onClose}>Vazgeç</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button></>}>
      <div className="space-y-4">
        {save.error && <ErrorBox error={save.error} />}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Field label="Kod" hint={isNew ? "küçük harf, rakam, . _ -" : "Kod değiştirilemez"}>{(id) => <Input id={id} value={form.code} disabled={!isNew} onChange={(e) => setForm({ ...form, code: e.target.value })} />}</Field>
          <Field label="Ad">{(id) => <Input id={id} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
          <div className="flex items-end pb-2"><Checkbox label="Aktif" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} /></div>
        </div>
        <div>
          <h3 className="mb-1 font-semibold">İdeal çevrim süreleri</h3>
          <p className="mb-2 text-[12px] text-muted">Bir parçanın ideal koşulda üretim süresi (saniye). Boş bırakılan makinede bu ürün için performans hesaplanmaz.</p>
          <Table>
            <thead><tr><th>Makine</th><th className="w-40">Çevrim (sn)</th><th className="text-right">İdeal hız</th></tr></thead>
            <tbody className="tabular">
              {machines.map((m) => {
                const v = Number((cycles[m.id] ?? "").replace(",", "."));
                return (
                  <tr key={m.id}>
                    <td>{m.name} <span className="text-muted">({m.code})</span></td>
                    <td><Input inputMode="decimal" className="h-8" value={cycles[m.id] ?? ""} onChange={(e) => setCycles({ ...cycles, [m.id]: e.target.value })} aria-label={`${m.code} çevrim süresi`} /></td>
                    <td className="text-right text-ink-2">{v > 0 ? `${(3600 / v).toLocaleString("tr-TR", { maximumFractionDigits: 0 })} adet/sa` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </div>
      </div>
    </Dialog>
  );
}

// --- Vardiyalar ve çalışma düzenleri ---------------------------------------------

const DAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"];

const hhmm = (t: string) => t.slice(0, 5);
const stopsText = (stops: PlannedStop[]) => stops.map((p) => `${p.name} ${hhmm(p.start_local)} (${p.duration_minutes} dk)`).join(", ") || "—";
const versionText = (v: Pick<ShiftVersion, "start_local" | "end_local" | "days_mask">) =>
  `${hhmm(v.start_local)}–${hhmm(v.end_local)} · ${DAYS.filter((_, i) => v.days_mask & (1 << i)).join(", ")}`;
const validText = (d: string | null) => (d ? `${dayText(d)} tarihinden itibaren` : "Başlangıçtan beri");

function Shifts() {
  const [site, setSite, sites] = useSiteParam();
  const shifts = useQuery({ queryKey: ["shifts", site?.id], queryFn: () => api<Shift[]>(`/api/shifts?site_id=${site!.id}`), enabled: !!site });
  const [edit, setEdit] = useState<Shift | "new" | null>(null);
  const today = todayLocal();
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 p-4">
          <p className="max-w-2xl text-ink-2">
            Saatler fabrika yerel saatidir; bitiş başlangıçtan önceyse vardiya gece yarısını aşar. Saat veya mola değişikliği
            seçtiğiniz tarihten itibaren geçerli olur; önceki günlerin raporları eski saatlerle hesaplanmaya devam eder.
          </p>
          <div className="flex items-center gap-2">
            <SitePicker value={site} onChange={setSite} sites={sites} />
            <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEdit("new")} disabled={!site}>Vardiya ekle</Button>
          </div>
        </div>
        {shifts.isLoading ? <Spinner /> : (
          <Table>
            <thead><tr><th>Ad</th><th>Saat</th><th>Günler</th><th>Planlı duruşlar</th><th>Geçerlilik</th><th /></tr></thead>
            <tbody className="tabular">
              {(shifts.data ?? []).map((s) => {
                const upcoming = s.versions.filter((v) => v.valid_from && v.valid_from > today);
                return (
                  <tr key={s.id}>
                    <td className="font-medium">{s.name}</td>
                    <td>{hhmm(s.start_local)}–{hhmm(s.end_local)}</td>
                    <td className="text-ink-2">{DAYS.filter((_, i) => s.days_mask & (1 << i)).join(", ")}</td>
                    <td className="text-ink-2">{stopsText(s.planned_stops)}</td>
                    <td className="text-ink-2">
                      {s.valid_from && s.valid_from > today ? <Badge tone="warning">{dayText(s.valid_from)} tarihinden itibaren</Badge> : validText(s.valid_from)}
                      {upcoming.length > 0 && !(s.valid_from && s.valid_from > today) && (
                        <div><Badge tone="accent">{upcoming.map((v) => dayText(v.valid_from!)).join(", ")} itibaren değişiyor</Badge></div>
                      )}
                    </td>
                    <td className="text-right"><Button size="sm" onClick={() => setEdit(s)}>Düzenle</Button></td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
        <ShiftDialog shift={edit} siteId={site?.id} onClose={() => setEdit(null)} />
      </Card>
      {site && <Patterns siteId={site.id} shifts={shifts.data ?? []} />}
    </div>
  );
}

/**
 * Çalışma düzenleri × vardiyalar. Düzenler Vardiya planı ekranında hatlara atanır. Başlamış bir planda kullanılan
 * düzenin vardiyaları değiştirilemez (geçmiş raporlar değişmesin); yeni düzen oluşturulur.
 */
function Patterns({ siteId, shifts }: { siteId: number; shifts: Shift[] }) {
  const qc = useQueryClient();
  const patterns = useQuery({ queryKey: ["work-patterns", siteId], queryFn: () => api<WorkPattern[]>(`/api/work-patterns?site_id=${siteId}`) });
  const [edit, setEdit] = useState<WorkPattern | "new" | null>(null);
  const toggle = useMutation({
    mutationFn: ({ p, shiftId }: { p: WorkPattern; shiftId: number }) => {
      const ids = p.shift_ids.includes(shiftId) ? p.shift_ids.filter((x) => x !== shiftId) : [...p.shift_ids, shiftId];
      return api(`/api/work-patterns/${p.id}`, { method: "PATCH", json: { shift_ids: ids } });
    },
    onSuccess: () => void qc.invalidateQueries(),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 p-4">
        <div className="max-w-2xl">
          <h3 className="font-medium">Çalışma düzenleri</h3>
          <p className="mt-1 text-[13px] text-ink-2">
            Bir düzen, hattın o gün hangi vardiyalarda üretim yapacağını belirler; düzenler <Link className="text-accent underline" to="/planning">Vardiya planı</Link> ekranında
            hatlara tarih aralığıyla atanır. Plan girilmemiş günlerde hat bütün vardiyalarda çalışır. Vardiyası olmayan düzen "üretim yok" demektir.
          </p>
        </div>
        <Button icon={<Plus className="size-4" />} onClick={() => setEdit("new")}>Düzen ekle</Button>
      </div>
      {toggle.error && <div className="px-4 pb-3"><ErrorBox error={toggle.error} /></div>}
      {patterns.isLoading ? <Spinner /> : (patterns.data ?? []).length > 0 && (
        <Table>
          <thead>
            <tr>
              <th>Düzen</th>
              {shifts.map((s) => <th key={s.id} className="text-center">{s.name}<div className="tabular text-[11px] font-normal text-muted">{hhmm(s.start_local)}–{hhmm(s.end_local)}</div></th>)}
              <th />
            </tr>
          </thead>
          <tbody>
            {(patterns.data ?? []).map((p) => (
              <tr key={p.id}>
                <td className="font-medium">
                  {p.name}
                  {p.locked && <div className="text-[12px] font-normal text-muted">Başlamış planda kullanıldı; vardiyaları değiştirilemez</div>}
                </td>
                {shifts.map((s) => (
                  <td key={s.id} className="text-center">
                    <input type="checkbox" className="size-4 accent-[var(--accent)] disabled:opacity-40" checked={p.shift_ids.includes(s.id)}
                      disabled={p.locked || toggle.isPending} aria-label={`${p.name} ${s.name}`}
                      title={p.locked ? "Bu düzen başlamış planlarda kullanıldı; farklı vardiyalar için yeni bir düzen oluşturun" : undefined}
                      onChange={() => toggle.mutate({ p, shiftId: s.id })} />
                  </td>
                ))}
                <td className="text-right"><Button size="sm" onClick={() => setEdit(p)}>Düzenle</Button></td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <PatternDialog pattern={edit} siteId={siteId} onClose={() => setEdit(null)} />
    </Card>
  );
}

function PatternDialog({ pattern, siteId, onClose }: { pattern: WorkPattern | "new" | null; siteId: number; onClose: () => void }) {
  const invalidate = useInvalidate();
  const p = pattern && pattern !== "new" ? pattern : null;
  const [name, setName] = useState("");
  useEffect(() => setName(p?.name ?? ""), [pattern]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => p ? api(`/api/work-patterns/${p.id}`, { method: "PATCH", json: { name } }) : api("/api/work-patterns", { method: "POST", json: { site_id: siteId, name } }),
    onSuccess: () => { invalidate(); onClose(); },
  });
  const del = useMutation({ mutationFn: () => api(`/api/work-patterns/${p!.id}`, { method: "DELETE" }), onSuccess: () => { invalidate(); onClose(); } });
  return (
    <Dialog open={!!pattern} onClose={onClose} title={p ? `Düzen: ${p.name}` : "Yeni çalışma düzeni"}
      footer={<>{p && <Button variant="danger" className="mr-auto" loading={del.isPending} disabled={p.in_use} onClick={() => del.mutate()}
        title={p.in_use ? "Hat planlarında kullanılıyor" : undefined}>Sil</Button>}<Button variant="ghost" onClick={onClose}>Vazgeç</Button>
        <Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button></>}>
      <div className="space-y-3">
        {(save.error || del.error) && <ErrorBox error={save.error || del.error} />}
        <Field label="Ad" hint={p ? undefined : "Ör. 1 vardiya, 2 vardiya, 3 vardiya, Üretim yok. Vardiyalarını tablodan işaretleyin."}>
          {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        {p?.in_use && <p className="text-[13px] text-ink-2">Bu düzen hat planlarında kullanıldığı için silinemez.</p>}
      </div>
    </Dialog>
  );
}

function ShiftDialog({ shift, siteId, onClose }: { shift: Shift | "new" | null; siteId?: number; onClose: () => void }) {
  const invalidate = useInvalidate();
  const s = shift && shift !== "new" ? shift : null;
  const today = todayLocal();
  const blank = { name: "", start_local: "08:00", end_local: "16:00", days_mask: 63, planned_stops: [] as PlannedStop[] };
  const [form, setForm] = useState(blank);
  // Yeni vardiya: boş → başlangıçtan beri. Değişiklik: varsayılan bugünden itibaren; "bütün geçmiş" → null
  const [validFrom, setValidFrom] = useState("");
  const [rewriteHistory, setRewriteHistory] = useState(false);
  useEffect(() => {
    setForm(s ? { name: s.name, start_local: hhmm(s.start_local), end_local: hhmm(s.end_local), days_mask: s.days_mask, planned_stops: s.planned_stops.map((p) => ({ ...p, start_local: hhmm(p.start_local) })) } : blank);
    setValidFrom(s ? today : "");
    setRewriteHistory(false);
  }, [shift]); // eslint-disable-line react-hooks/exhaustive-deps
  const effective = s && rewriteHistory ? null : validFrom || null;
  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, planned_stops: form.planned_stops.map(({ name, start_local, duration_minutes }) => ({ name, start_local, duration_minutes })), valid_from: effective };
      return api(s ? `/api/shifts/${s.id}` : "/api/shifts", { method: s ? "PUT" : "POST", json: s ? body : { ...body, site_id: siteId } });
    },
    onSuccess: () => { invalidate(); onClose(); },
  });
  const del = useMutation({ mutationFn: () => api(`/api/shifts/${s!.id}`, { method: "DELETE" }), onSuccess: () => { invalidate(); onClose(); } });
  const undo = useMutation({ mutationFn: (versionId: number) => api(`/api/shifts/${s!.id}/versions/${versionId}`, { method: "DELETE" }), onSuccess: () => { invalidate(); onClose(); } });
  const pastWarning = s && (rewriteHistory || (validFrom && validFrom < today));
  return (
    <Dialog open={!!shift} onClose={onClose} title={s ? `Vardiya: ${s.name}` : "Yeni vardiya"}
      footer={<>{s && <Button variant="danger" className="mr-auto" loading={del.isPending} onClick={() => del.mutate()}>Sil</Button>}<Button variant="ghost" onClick={onClose}>Vazgeç</Button>
        <Button variant="primary" loading={save.isPending} disabled={!!s && !rewriteHistory && !validFrom} onClick={() => save.mutate()}>Kaydet</Button></>}>
      <div className="space-y-4">
        {(save.error || del.error || undo.error) && <ErrorBox error={save.error || del.error || undo.error} />}
        <Field label="Ad" hint={s ? "Ad değişikliği bütün geçmişe uygulanır" : undefined}>{(id) => <Input id={id} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Başlangıç">{(id) => <Input id={id} type="time" value={form.start_local} onChange={(e) => setForm({ ...form, start_local: e.target.value })} />}</Field>
          <Field label="Bitiş">{(id) => <Input id={id} type="time" value={form.end_local} onChange={(e) => setForm({ ...form, end_local: e.target.value })} />}</Field>
        </div>
        <fieldset>
          <legend className="mb-1 text-[13px] font-medium text-ink-2">Günler (vardiyanın başladığı gün)</legend>
          <div className="flex flex-wrap gap-1.5">
            {DAYS.map((d, i) => {
              const on = !!(form.days_mask & (1 << i));
              return (
                <button key={d} aria-pressed={on} onClick={() => setForm({ ...form, days_mask: form.days_mask ^ (1 << i) })}
                  className={`h-9 w-12 rounded-lg border text-[13px] font-medium ${on ? "border-accent bg-accent text-accent-ink" : "border-line text-ink-2 hover:bg-surface-2"}`}>{d}</button>
              );
            })}
          </div>
        </fieldset>
        <div>
          <div className="mb-1 flex items-center justify-between">
            <span className="text-[13px] font-medium text-ink-2">Planlı duruşlar (mola, yemek)</span>
            <Button size="sm" variant="ghost" icon={<Plus className="size-4" />} onClick={() => setForm({ ...form, planned_stops: [...form.planned_stops, { name: "Mola", start_local: "10:00", duration_minutes: 15 }] })}>Ekle</Button>
          </div>
          {form.planned_stops.map((p, i) => (
            <div key={i} className="mb-2 flex items-center gap-2">
              <Input value={p.name} onChange={(e) => setForm({ ...form, planned_stops: form.planned_stops.map((x, j) => j === i ? { ...x, name: e.target.value } : x) })} aria-label="Ad" />
              <Input type="time" className="w-32" value={p.start_local} onChange={(e) => setForm({ ...form, planned_stops: form.planned_stops.map((x, j) => j === i ? { ...x, start_local: e.target.value } : x) })} aria-label="Başlangıç" />
              <Input type="number" className="w-24" min={1} value={p.duration_minutes} onChange={(e) => setForm({ ...form, planned_stops: form.planned_stops.map((x, j) => j === i ? { ...x, duration_minutes: Number(e.target.value) } : x) })} aria-label="Süre (dk)" />
              <span className="text-[12px] text-muted">dk</span>
              <button className="rounded p-1.5 text-muted hover:text-danger" onClick={() => setForm({ ...form, planned_stops: form.planned_stops.filter((_, j) => j !== i) })} aria-label="Kaldır"><Trash2 className="size-4" /></button>
            </div>
          ))}
        </div>

        <div className="space-y-2 rounded-lg border border-line p-3">
          <Field label={s ? "Saatler şu tarihten itibaren geçerli" : "Geçerlilik başlangıcı"}
            hint={s ? "Bu tarihten sonraki planlanmış değişiklikler bunun yerine geçer" : "Boş bırakılırsa başlangıçtan beri geçerli sayılır"}>
            {(id) => <Input id={id} type="date" className="w-48" value={validFrom} disabled={rewriteHistory} onChange={(e) => setValidFrom(e.target.value)} />}
          </Field>
          {s && <Checkbox label="Bütün geçmişi değiştir (yanlış girilmiş vardiyayı düzeltmek için)" checked={rewriteHistory} onChange={(e) => setRewriteHistory(e.target.checked)} />}
          {pastWarning && <p className="text-[13px] text-[var(--status-serious)]">Geçmiş günlerin raporları bu saatlerle yeniden hesaplanacak.</p>}
        </div>

        {s && s.versions.length > 1 && (
          <div>
            <div className="mb-1 text-[13px] font-medium text-ink-2">Sürümler</div>
            <ul className="divide-y divide-line rounded-lg border border-line text-[13px]">
              {s.versions.map((v) => (
                <li key={v.id} className="flex items-center gap-2 px-3 py-2">
                  <div className="flex-1">
                    <div className="font-medium">{validText(v.valid_from)}</div>
                    <div className="tabular text-ink-2">{versionText(v)} · {stopsText(v.planned_stops)}</div>
                  </div>
                  <Button size="sm" variant="ghost" icon={<Undo2 className="size-4" />} loading={undo.isPending && undo.variables === v.id}
                    title="Bu sürümü sil; önceki sürüm o günden itibaren yeniden geçerli olur" onClick={() => undo.mutate(v.id)}>Geri al</Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Dialog>
  );
}

// --- Duruş nedenleri --------------------------------------------------------------

function Reasons() {
  const reasons = useQuery({ queryKey: ["reasons"], queryFn: () => api<DowntimeReason[]>("/api/downtime-reasons") });
  const [edit, setEdit] = useState<DowntimeReason | "new" | null>(null);
  return (
    <Card>
      <div className="flex items-center justify-between p-4">
        <p className="text-ink-2">"Planlı" kategorisindeki nedenler planlı süreden düşülür; diğerleri kullanılabilirlik kaybıdır.</p>
        <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setEdit("new")}>Neden ekle</Button>
      </div>
      {reasons.isLoading ? <Spinner /> : (
        <Table>
          <thead><tr><th>Kod</th><th>Ad</th><th>Kategori</th><th>Durum</th><th /></tr></thead>
          <tbody>
            {(reasons.data ?? []).map((r) => (
              <tr key={r.id}>
                <td className="font-mono">{r.code}</td>
                <td className="font-medium">
                  <span className="inline-flex items-center gap-2">
                    {r.color && <span className="inline-block size-3 rounded-sm" style={{ background: reasonColor(r.category, r.color) }} aria-hidden />}
                    {r.name}
                  </span>
                </td>
                <td><CategoryTag category={r.category} /></td>
                <td>{r.is_active ? <Badge tone="good">Aktif</Badge> : <Badge>Pasif</Badge>}</td>
                <td className="text-right"><Button size="sm" onClick={() => setEdit(r)}>Düzenle</Button></td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <ReasonDialog reason={edit} onClose={() => setEdit(null)} />
    </Card>
  );
}

function ReasonDialog({ reason, onClose }: { reason: DowntimeReason | "new" | null; onClose: () => void }) {
  const invalidate = useInvalidate();
  const r = reason && reason !== "new" ? reason : null;
  const [form, setForm] = useState({ code: "", name: "", category: "unplanned" as DowntimeReason["category"], color: null as ReasonColor | null, is_active: true });
  useEffect(() => {
    setForm({ code: r?.code ?? "", name: r?.name ?? "", category: r?.category ?? "unplanned", color: r?.color ?? null, is_active: r?.is_active ?? true });
  }, [reason]); // eslint-disable-line react-hooks/exhaustive-deps
  // Renk yalnızca plansız nedenlerde (farklı arızaları ayırmak için); diğer kategoriler kendi rengini kullanır
  const body = { ...form, color: form.category === "unplanned" ? form.color : null };
  const save = useMutation({
    mutationFn: () => r ? api(`/api/downtime-reasons/${r.id}`, { method: "PATCH", json: { name: body.name, category: body.category, color: body.color, is_active: body.is_active } }) : api("/api/downtime-reasons", { method: "POST", json: body }),
    onSuccess: () => { invalidate(); onClose(); },
  });
  return (
    <Dialog open={!!reason} onClose={onClose} title={r ? `Neden: ${r.name}` : "Yeni duruş nedeni"}
      footer={<><Button variant="ghost" onClick={onClose}>Vazgeç</Button><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button></>}>
      <div className="space-y-4">
        {save.error && <ErrorBox error={save.error} />}
        <div className="grid grid-cols-2 gap-4">
          <Field label="Kod">{(id) => <Input id={id} value={form.code} disabled={!!r} onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })} />}</Field>
          <Field label="Kategori">{(id) => (
            <Select id={id} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value as DowntimeReason["category"] })}>
              <option value="unplanned">Plansız</option>
              <option value="changeover">Ürün/takım değişimi</option>
              <option value="planned">Planlı</option>
            </Select>
          )}</Field>
        </div>
        <Field label="Ad">{(id) => <Input id={id} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />}</Field>
        {form.category === "unplanned" && (
          <div>
            <div className="mb-1.5 text-[13px] font-medium text-ink-2">Renk (zaman çizelgesi ve Pareto'da)</div>
            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Renk">
              {[{ key: null, label: "Kategori rengi" }, ...REASON_COLORS].map((c) => (
                <button
                  key={c.key ?? "none"}
                  type="button"
                  role="radio"
                  aria-checked={form.color === c.key}
                  title={c.label}
                  aria-label={c.label}
                  onClick={() => setForm({ ...form, color: c.key })}
                  className={cn("size-8 rounded-md border border-line", form.color === c.key && "ring-2 ring-accent ring-offset-2 ring-offset-surface")}
                  style={{ background: reasonColor("unplanned", c.key) }}
                />
              ))}
            </div>
            <p className="mt-1 text-[12px] text-muted">{form.color ? REASON_COLORS.find((c) => c.key === form.color)?.label : "Kategori rengi (kırmızı)"}</p>
          </div>
        )}
        <Checkbox label="Aktif (pasif nedenler operatöre gösterilmez; geçmiş kayıtlar korunur)" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
      </div>
    </Dialog>
  );
}

// --- Fabrika ayarları ---------------------------------------------------------------

function Settings() {
  const { user } = useAuth();
  const invalidate = useInvalidate();
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<PlantSettings>("/api/settings") });
  const [form, setForm] = useState<PlantSettings | null>(null);
  useEffect(() => { if (settings.data) setForm(settings.data); }, [settings.data]);
  const save = useMutation({ mutationFn: () => api("/api/settings", { method: "PATCH", json: form }), onSuccess: invalidate });
  const admin = can(user, "admin");
  if (!form) return <Spinner />;
  return (
    <Card className="max-w-2xl p-5">
      {!admin && <p className="mb-4 text-ink-2">Ayarları yalnızca yönetici değiştirebilir.</p>}
      {save.error && <div className="mb-3"><ErrorBox error={save.error} /></div>}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Field label="Saat dilimi" hint="IANA adı, ör. Europe/Istanbul">{(id) => <Input id={id} disabled={!admin} value={form.timezone} onChange={(e) => setForm({ ...form, timezone: e.target.value })} />}</Field>
        <Field label="Mikro duruş eşiği (sn)" hint="Daha kısa duruşlar kayıt açmaz; performans kaybına yansır">{(id) => <Input id={id} type="number" disabled={!admin} value={form.min_downtime_seconds} onChange={(e) => setForm({ ...form, min_downtime_seconds: Number(e.target.value) })} />}</Field>
        <Field label="Ham telemetri saklama (gün)">{(id) => <Input id={id} type="number" disabled={!admin} value={form.raw_retention_days} onChange={(e) => setForm({ ...form, raw_retention_days: Number(e.target.value) })} />}</Field>
        <Field label="Edge zaman aşımı (sn)" hint="Bu süre heartbeat gelmezse uyarı verilir">{(id) => <Input id={id} type="number" disabled={!admin} value={form.edge_heartbeat_timeout_seconds} onChange={(e) => setForm({ ...form, edge_heartbeat_timeout_seconds: Number(e.target.value) })} />}</Field>
        <Field label="Endüktif reaktif sınırı (%)" hint="Bağlantı gücü 50 kVA ve üstünde genelde 20, altında 33. Tarifenizden doğrulayın.">{(id) => <Input id={id} type="number" min={1} max={100} disabled={!admin} value={form.energy_inductive_limit_pct} onChange={(e) => setForm({ ...form, energy_inductive_limit_pct: Number(e.target.value) })} />}</Field>
        <Field label="Kapasitif reaktif sınırı (%)" hint="Bağlantı gücü 50 kVA ve üstünde genelde 15, altında 20. Tarifenizden doğrulayın.">{(id) => <Input id={id} type="number" min={1} max={100} disabled={!admin} value={form.energy_capacitive_limit_pct} onChange={(e) => setForm({ ...form, energy_capacitive_limit_pct: Number(e.target.value) })} />}</Field>
      </div>
      {admin && <div className="mt-5 flex justify-end"><Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button></div>}
      {save.isSuccess && <p className="mt-2 text-success" role="status">Kaydedildi.</p>}
    </Card>
  );
}
