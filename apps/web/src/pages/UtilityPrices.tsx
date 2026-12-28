// Birim fiyatlar: her ay gelen faturaya göre elektrik, su, doğalgaz vb. fiyatları.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ChevronLeft, ChevronRight, ListPlus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { SitePicker, useSiteParam } from "../components/SitePicker";
import { Button, Card, Dialog, ErrorBox, Input, PageHeader, Spinner, Table } from "../components/ui";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { num, todayLocal } from "../lib/format";
import { useUrlState } from "../lib/url-state";
import { amountText, lira, parseAmount, priceText, type Utility, type UtilityPrice } from "../lib/utilities";
import type { Site } from "../lib/types";

const MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
const monthName = (m: string) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}`;

export function UtilityPricesPage() {
  const { user } = useAuth();
  const configure = can(user, "configure");
  const [site, setSite, sites] = useSiteParam();
  const current = todayLocal().slice(0, 7);
  const [yearRaw, setYear] = useUrlState("yil", current.slice(0, 4));
  const year = /^20\d\d$/.test(yearRaw) ? Number(yearRaw) : Number(current.slice(0, 4));
  const [month, setMonth] = useState<string | null>(null);
  const [manage, setManage] = useState(false);
  const utilities = useQuery({ queryKey: ["utilities"], queryFn: () => api<Utility[]>("/api/utilities") });
  const prices = useQuery({ queryKey: ["utility-prices", site?.id, year], queryFn: () => api<UtilityPrice[]>(`/api/utility-prices?year=${year}&site_id=${site!.id}`), enabled: !!site });
  const error = utilities.error ?? prices.error;
  const byCell = new Map((prices.data ?? []).map((p) => [`${p.month}:${p.utility_id}`, p]));

  return (
    <div className="mx-auto max-w-[1400px]">
      <Link to="/energy" className="mb-3 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink"><ArrowLeft className="size-4" /> Enerji</Link>
      <PageHeader title="Birim fiyatlar" subtitle="Her ay gelen faturaya göre girilir. Elektrik fiyatı enerji raporundaki maliyette kullanılır."
        actions={<>
          <SitePicker value={site} onChange={setSite} sites={sites} />
          <div className="inline-flex items-center gap-1">
            <Button aria-label="Önceki yıl" icon={<ChevronLeft className="size-4" />} disabled={year <= 2000} onClick={() => setYear(String(year - 1))} />
            <span className="tabular min-w-14 text-center font-semibold">{year}</span>
            <Button aria-label="Sonraki yıl" icon={<ChevronRight className="size-4" />} disabled={year >= 2099} onClick={() => setYear(String(year + 1))} />
          </div>
          {configure && <Button icon={<ListPlus className="size-4" />} onClick={() => setManage(true)}>Kalemleri düzenle</Button>}
        </>} />
      {error ? <ErrorBox error={error} /> : !utilities.data || !prices.data ? <Spinner /> : (
        <Card>
          <Table>
            <thead>
              <tr><th>Ay</th>{utilities.data.map((u) => <th key={u.id} className="text-right">{u.name} <span className="font-normal">(₺/{u.unit})</span></th>)}{configure && <th />}</tr>
            </thead>
            <tbody className="tabular">
              {MONTHS.map((name, i) => {
                const m = `${year}-${String(i + 1).padStart(2, "0")}`;
                const filled = utilities.data.some((u) => byCell.has(`${m}:${u.id}`));
                return (
                  <tr key={m} className={m === current ? "bg-surface-2" : ""}>
                    <td className="font-medium">{name}{m === current && <span className="ml-2 text-[12px] font-normal text-muted">bu ay</span>}</td>
                    {utilities.data.map((u) => {
                      const p = byCell.get(`${m}:${u.id}`);
                      return (
                        <td key={u.id} className="text-right" title={p?.note ?? undefined}>
                          {p ? <span className="font-medium">{priceText(p.unit_price)}</span> : <span className="text-muted">—</span>}
                          {p?.invoice_amount != null && <div className="text-[12px] text-muted">{lira(p.invoice_amount)} / {num(p.invoice_quantity, 1)} {u.unit}</div>}
                          {p?.note && <div className="ml-auto max-w-48 truncate text-[12px] text-muted">{p.note}</div>}
                        </td>
                      );
                    })}
                    {configure && <td className="text-right"><Button size="sm" aria-label={`${monthName(m)} fiyatlarını ${filled ? "düzenle" : "gir"}`} onClick={() => setMonth(m)}>{filled ? "Düzenle" : "Fiyat gir"}</Button></td>}
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </Card>
      )}
      <p className="mt-3 max-w-3xl text-[13px] text-ink-2">
        Fiyatı girilmemiş aylarda maliyet, en son girilen önceki ayın fiyatıyla hesaplanır ve raporda “tahmini” olarak gösterilir. Aylar karşılaştırılabilsin diye fiyatları hep aynı esasla girin (örneğin hepsi KDV hariç, dağıtım bedeli dahil).
      </p>
      {configure && <MonthDialog month={month} site={site} utilities={utilities.data ?? []} prices={(prices.data ?? []).filter((p) => p.month === month)} onClose={() => setMonth(null)} />}
      {configure && <UtilitiesDialog open={manage} utilities={utilities.data ?? []} onClose={() => setManage(false)} />}
    </div>
  );
}

interface Entry { amount: string; quantity: string; price: string; note: string }
const EMPTY: Entry = { amount: "", quantity: "", price: "", note: "" };

/** Tutar ve miktar birlikte girildiyse birim fiyat onlardan hesaplanır; elle yazılan kullanılmaz. */
function resolve(e: Entry): { price: number | null; computed: boolean; error: string | null } {
  const [amount, quantity, price] = [e.amount, e.quantity, e.price].map(parseAmount) as [number | null, number | null, number | null];
  if ([amount, quantity, price].some((v) => v !== null && Number.isNaN(v))) return { price: null, computed: false, error: "Sayı okunamadı. Ondalık için virgül kullanın (ör. 1234,56); 1.234 gibi belirsiz yazmayın." };
  if ((amount === null) !== (quantity === null)) return { price: null, computed: false, error: "Tutar ve miktarı birlikte girin." };
  if ([amount, quantity, price].some((v) => v === 0)) return { price: null, computed: false, error: "Değer sıfırdan büyük olmalı." };
  if (e.note.trim() && amount === null && price === null) return { price: null, computed: false, error: "Not, fiyatla birlikte kaydedilir; fiyat da girin." };
  return amount !== null && quantity !== null ? { price: amount / quantity, computed: true, error: null } : { price, computed: false, error: null };
}

function MonthDialog({ month, site, utilities, prices, onClose }: { month: string | null; site: Site | undefined; utilities: Utility[]; prices: UtilityPrice[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<Record<number, Entry>>({});
  const save = useMutation({
    mutationFn: () => api(`/api/utility-prices/${month}?site_id=${site!.id}`, {
      method: "PUT",
      json: { prices: utilities.map((u) => {
        const e = form[u.id] ?? EMPTY;
        const r = resolve(e);
        return { utility_id: u.id, unit_price: r.computed ? null : r.price, invoice_amount: parseAmount(e.amount), invoice_quantity: parseAmount(e.quantity), note: e.note.trim() || null };
      }) },
    }),
    onSuccess: () => { for (const k of ["utility-prices", "utilities", "energy-report"]) void qc.invalidateQueries({ queryKey: [k] }); onClose(); },
  });
  // Form yalnızca diyalog açılırken doldurulur; arka plandaki yenileme yazılanı silmesin
  useEffect(() => {
    setForm(Object.fromEntries(prices.map((p) => [p.utility_id, { amount: amountText(p.invoice_amount), quantity: amountText(p.invoice_quantity), price: amountText(p.unit_price), note: p.note ?? "" }])));
    save.reset();
  }, [month]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (id: number, patch: Partial<Entry>) => setForm((f) => ({ ...f, [id]: { ...(f[id] ?? EMPTY), ...patch } }));
  const invalid = utilities.some((u) => resolve(form[u.id] ?? EMPTY).error);

  return (
    <Dialog open={!!month} onClose={onClose} wide title={month ? `${monthName(month)} birim fiyatları` : ""}
      footer={<><Button variant="ghost" onClick={onClose}>Vazgeç</Button><Button variant="primary" disabled={invalid || !site} loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button></>}>
      <p className="mb-4 text-ink-2">Birim fiyatı doğrudan yazın ya da faturadaki tutar ve miktarı girin; birim fiyat hesaplanır. Boş bıraktığınız kalemin o ayki fiyatı silinir.</p>
      {save.error && <div className="mb-3"><ErrorBox error={save.error} /></div>}
      <div className="space-y-4">
        {utilities.map((u) => {
          const e = form[u.id] ?? EMPTY;
          const r = resolve(e);
          const field = (key: keyof Entry, label: string, extra: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
            <label className="flex min-w-0 flex-col gap-1 text-[12px] text-muted">{label}
              <Input aria-label={`${u.name}: ${label}`} value={e[key]} onChange={(x) => set(u.id, { [key]: x.target.value })} {...(key === "note" ? { maxLength: 200 } : { inputMode: "decimal" as const })} {...extra} />
            </label>
          );
          return (
            <fieldset key={u.id} className="border-t border-line pt-3 first:border-t-0 first:pt-0">
              <legend className="sr-only">{u.name}</legend>
              <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-[110px_1fr_1fr_1fr_1.2fr]">
                <div className="col-span-2 self-center font-medium sm:col-span-1 sm:pt-5" aria-hidden>{u.name}</div>
                {field("amount", "Fatura tutarı (₺)")}
                {field("quantity", `Miktar (${u.unit})`)}
                {field("price", `Birim fiyat (₺/${u.unit})`, r.computed ? { disabled: true, value: priceText(r.price) } : {})}
                {field("note", "Not")}
              </div>
              {r.error && <p className="mt-1 text-[12px] text-danger" role="alert">{r.error}</p>}
            </fieldset>
          );
        })}
      </div>
    </Dialog>
  );
}

function UtilitiesDialog({ open, utilities, onClose }: { open: boolean; utilities: Utility[]; onClose: () => void }) {
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: ["utilities"] });
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("");
  const add = useMutation({ mutationFn: () => api("/api/utilities", { method: "POST", json: { name: name.trim(), unit: unit.trim() } }), onSuccess: () => { setName(""); setUnit(""); refresh(); } });
  return (
    <Dialog open={open} onClose={onClose} title="Fiyat kalemleri" footer={<Button variant="ghost" onClick={onClose}>Kapat</Button>}>
      <ul className="divide-y divide-line">{utilities.map((u) => <UtilityRow key={u.id} u={u} onChanged={refresh} />)}</ul>
      <form className="mt-4 border-t border-line pt-4" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
        <p className="mb-2 text-[13px] font-medium text-ink-2">Yeni kalem</p>
        <div className="flex gap-2">
          <Input aria-label="Yeni kalem adı" placeholder="Ad (ör. Atık su)" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
          <Input aria-label="Yeni kalem birimi" className="w-28" placeholder="Birim (m³)" maxLength={20} value={unit} onChange={(e) => setUnit(e.target.value)} />
          <Button type="submit" variant="primary" disabled={!name.trim() || !unit.trim()} loading={add.isPending}>Ekle</Button>
        </div>
        {add.error && <div className="mt-3"><ErrorBox error={add.error} /></div>}
      </form>
    </Dialog>
  );
}

function UtilityRow({ u, onChanged }: { u: Utility; onChanged: () => void }) {
  const [name, setName] = useState(u.name);
  const [unit, setUnit] = useState(u.unit);
  const save = useMutation({ mutationFn: () => api(`/api/utilities/${u.id}`, { method: "PATCH", json: { name: name.trim(), unit: unit.trim() } }), onSuccess: onChanged });
  const del = useMutation({ mutationFn: () => api(`/api/utilities/${u.id}`, { method: "DELETE" }), onSuccess: onChanged });
  const changed = name.trim() !== u.name || unit.trim() !== u.unit;
  const error = save.error ?? del.error;
  return (
    <li className="py-2">
      <div className="flex items-center gap-2">
        <Input aria-label={`${u.name} adı`} maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        <Input aria-label={`${u.name} birimi`} className="w-28" maxLength={20} disabled={u.code !== null || u.has_prices} title={u.has_prices ? "Fiyat girilmiş kalemin birimi değiştirilemez" : undefined} value={unit} onChange={(e) => setUnit(e.target.value)} />
        {changed ? <Button size="sm" variant="primary" disabled={!name.trim() || !unit.trim()} loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button>
          : <Button size="sm" variant="ghost" aria-label={`${u.name} sil`} disabled={u.code !== null || u.has_prices} title={u.code !== null ? "Enerji raporu kullanıyor; silinemez" : u.has_prices ? "Fiyat girilmiş kalem silinemez" : "Sil"} loading={del.isPending} icon={<Trash2 className="size-4" />} onClick={() => del.mutate()} />}
      </div>
      {error && <div className="mt-2"><ErrorBox error={error} /></div>}
    </li>
  );
}
