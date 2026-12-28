// Enerji analizörü tanımlama: PLC'deki DB'nin adresi, ofseti, düzeni ve analizörün yeri.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { hexWord, parseWord, type EnergyMeter, type MeterLayout } from "../lib/energy";
import { EDGE_KIND_LABEL, type Area, type Edge, type Line, type Machine, type MachineDetail, type Site } from "../lib/types";
import { Button, Checkbox, Dialog, ErrorBox, Field, Input, Select } from "./ui";

const EMPTY = {
  code: "", name: "", model: "Siemens SENTRON PAC3220", machine_id: "", parent_id: "", edge_id: "", host: "", port: "102", rack: "0", slot: "1",
  db_number: "", meter_index: "1", poll_s: "5", max_power_kw: "5000", demand_limit_kw: "", is_active: true,
  layout: "vmes" as MeterLayout, db_offset: "0", energy_unit: "", power_unit: "", status_ok: "", energy_address: "",
};
type Form = typeof EMPTY;

function toForm(m: EnergyMeter): Form {
  return {
    code: m.code, name: m.name, model: m.model ?? "", machine_id: String(m.machine_id ?? ""), parent_id: String(m.parent_id ?? ""), edge_id: String(m.edge_id),
    host: m.host, port: String(m.port), rack: String(m.rack), slot: String(m.slot), db_number: String(m.db_number), meter_index: String(m.meter_index),
    poll_s: String(m.poll_ms / 1000), max_power_kw: String(m.max_power_kw), demand_limit_kw: String(m.demand_limit_kw ?? ""), is_active: m.is_active,
    layout: m.layout, db_offset: String(m.db_offset), energy_unit: m.energy_unit ?? "", power_unit: m.power_unit ?? "",
    status_ok: m.status_ok === null ? "" : hexWord(m.status_ok), energy_address: m.energy_address ?? "",
  };
}

export function EnergyMeterDialog({ meter, site, meters, onClose, onDeleted }: {
  meter: EnergyMeter | "new" | null; site: Site | undefined; meters: EnergyMeter[]; onClose: () => void; onDeleted?: () => void;
}) {
  const qc = useQueryClient();
  const m = meter && meter !== "new" ? meter : null;
  const enabled = !!meter;
  const edges = useQuery({ queryKey: ["edges"], queryFn: () => api<Edge[]>("/api/edges"), enabled });
  const machines = useQuery({ queryKey: ["machines"], queryFn: () => api<Machine[]>("/api/machines"), enabled });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => api<Area[]>("/api/areas"), enabled });
  const lines = useQuery({ queryKey: ["lines"], queryFn: () => api<Line[]>("/api/lines"), enabled });
  const [form, setForm] = useState<Form>(EMPTY);
  const [confirm, setConfirm] = useState(false);
  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));

  const suite = form.layout === "energy_suite";
  const statusOk = parseWord(form.status_ok);

  const fillFromMachine = useMutation({
    mutationFn: (id: string) => api<MachineDetail>(`/api/machines/${id}`),
    onSuccess: ({ plc }, id) => {
      // Bu arada başka makine seçildiyse veya adres yazıldıysa dokunma
      if (plc) setForm((f) => (f.machine_id === id && !f.host ? { ...f, edge_id: String(plc.edge_id ?? ""), host: plc.host, port: String(plc.port), rack: String(plc.rack), slot: String(plc.slot) } : f));
    },
  });
  const save = useMutation({
    mutationFn: () => {
      const id = (v: string) => (v ? Number(v) : null);
      const body = {
        name: form.name.trim(), model: form.model.trim() || null, machine_id: id(form.machine_id), parent_id: id(form.parent_id), edge_id: id(form.edge_id),
        host: form.host.trim(), port: Number(form.port), rack: Number(form.rack), slot: Number(form.slot), db_number: Number(form.db_number),
        meter_index: Number(form.meter_index), poll_ms: Math.round(Number(form.poll_s) * 1000), max_power_kw: Number(form.max_power_kw), demand_limit_kw: id(form.demand_limit_kw), is_active: form.is_active,
        layout: form.layout, db_offset: Number(form.db_offset),
        ...(suite
          ? { meter_index: 1, energy_unit: form.energy_unit, power_unit: form.power_unit, status_ok: statusOk ?? null, energy_address: form.energy_address.trim() || null }
          : { energy_unit: null, power_unit: null, status_ok: null, energy_address: null }),
      };
      return m
        ? api(`/api/energy/meters/${m.id}`, { method: "PATCH", json: body })
        : api("/api/energy/meters", { method: "POST", json: { ...body, code: form.code.trim(), site_id: site?.id ?? null } });
    },
    onSuccess: () => { void qc.invalidateQueries(); onClose(); },
  });
  const del = useMutation({
    mutationFn: () => api(`/api/energy/meters/${m!.id}`, { method: "DELETE" }),
    onSuccess: () => { onClose(); onDeleted?.(); void qc.invalidateQueries({ queryKey: ["energy-meters"] }); },
  });
  const key = meter === "new" ? "new" : (m?.id ?? null);
  // Liste her birkaç saniyede tazelenir; form yalnızca diyalog açılırken doldurulur
  useEffect(() => {
    setForm(m ? toForm(m) : EMPTY);
    setConfirm(false);
    save.reset();
    del.reset();
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const areaIds = new Set((areas.data ?? []).filter((a) => a.site_id === (m?.site_id ?? site?.id)).map((a) => a.id));
  const lineIds = new Set((lines.data ?? []).filter((l) => areaIds.has(l.area_id)).map((l) => l.id));
  const siteMachines = (machines.data ?? []).filter((x) => lineIds.has(x.line_id));
  const text = (k: Exclude<keyof Form, "is_active" | "layout">, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (id: string) =>
    <Input id={id} {...props} value={form[k]} onChange={(e) => set({ [k]: e.target.value })} />;
  const ready = form.name.trim() && form.host.trim() && form.db_number && form.db_offset !== "" && form.edge_id && (!suite || (form.energy_unit && form.power_unit && statusOk !== undefined)) && (m || form.code.trim());

  return (
    <Dialog open={enabled} onClose={onClose} wide title={m ? `Analizör: ${m.name}` : "Yeni enerji analizörü"}
      footer={<>
        {m && (confirm
          ? <Button variant="danger" className="mr-auto" loading={del.isPending} onClick={() => del.mutate()}>Silmeyi onayla</Button>
          : <Button variant="danger" className="mr-auto" onClick={() => setConfirm(true)}>Sil</Button>)}
        <Button variant="ghost" onClick={onClose}>Vazgeç</Button>
        <Button variant="primary" disabled={!ready} loading={save.isPending} onClick={() => save.mutate()}>Kaydet</Button>
      </>}>
      <div className="space-y-5">
        {(save.error || del.error) && <ErrorBox error={save.error || del.error} />}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Ad">{text("name", { placeholder: "Kiefel 10" })}</Field>
          <Field label="Kod" hint={m ? "Kod değiştirilemez." : "Küçük harf, rakam ve tire; sonradan değiştirilemez."}>{text("code", { className: "font-mono", disabled: !!m, placeholder: "kiefel-10" })}</Field>
          <Field label="Model">{text("model")}</Field>
          <Field label="Makine" hint="Fabrika analizöründe boş bırakın.">
            {(id) => (
              <Select id={id} value={form.machine_id} onChange={(e) => { set({ machine_id: e.target.value }); if (!m && e.target.value) fillFromMachine.mutate(e.target.value); }}>
                <option value="">Makineye bağlı değil</option>
                {siteMachines.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.code})</option>)}
              </Select>
            )}
          </Field>
          <Field label="Üst sayaç" hint="Bu analizörün tüketimi başka bir sayaçtan da geçiyorsa seçin; toplamda iki kez sayılmaz.">
            {(id) => (
              <Select id={id} value={form.parent_id} onChange={(e) => set({ parent_id: e.target.value })}>
                <option value="">Yok (toplama girer)</option>
                {meters.filter((x) => x.id !== m?.id).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </Select>
            )}
          </Field>
          <Field label="En yüksek güç (kW)" hint="Bu gücün üstüne karşılık gelen sayaç sıçraması tüketim sayılmaz.">{text("max_power_kw", { type: "number", min: 1 })}</Field>
          <Field label="Sözleşme gücü (kW)" hint="Elektrik sözleşmesindeki güç. Raporda demand bununla karşılaştırılır; bilinmiyorsa boş bırakın.">{text("demand_limit_kw", { type: "number", min: 1 })}</Field>
        </div>
        <fieldset className="grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
          <legend className="sr-only">PLC bağlantısı</legend>
          <Field label="PLC adresi" hint="Analizörü okuyan PLC'nin IP adresi.">{text("host", { className: "font-mono", placeholder: "10.146.168.10" })}</Field>
          <Field label="Edge" hint="PLC'yi okuyan Node-RED.">
            {(id) => (
              <Select id={id} value={form.edge_id} onChange={(e) => set({ edge_id: e.target.value })}>
                <option value="">Seçin</option>
                {(edges.data ?? []).filter((x) => x.is_active || String(x.id) === form.edge_id).map((x) => <option key={x.id} value={x.id}>{x.name} · {EDGE_KIND_LABEL[x.kind]}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Veri düzeni" hint={suite ? "PLC'deki EnS_typeEnergyAdv yapısı olduğu gibi okunur." : "docs/plc/EnergyMeter.scl ile oluşturulan DB_Energy."}>
            {(id) => (
              <Select id={id} value={form.layout} onChange={(e) => {
                const layout = e.target.value as MeterLayout;
                set({ layout, ...(layout === "energy_suite" && { energy_unit: form.energy_unit || "kWh", power_unit: form.power_unit || "kW" }) });
              }}>
                <option value="vmes">V-MES (DB_Energy)</option>
                <option value="energy_suite">Siemens Energy Suite</option>
              </Select>
            )}
          </Field>
          <div className={`grid gap-4 ${suite ? "grid-cols-2" : "grid-cols-3"}`}>
            <Field label="DB numarası">{text("db_number", { type: "number", min: 1, max: 65535, placeholder: suite ? "120" : "100" })}</Field>
            <Field label="Başlangıç ofseti" hint={suite ? "voltage1N'in ofseti" : "Meter[1]'in ofseti"}>{text("db_offset", { type: "number", min: 0, step: 2, placeholder: "0" })}</Field>
            {!suite && <Field label="Sıra" hint="Meter[n]">{text("meter_index", { type: "number", min: 1, max: 409 })}</Field>}
          </div>
          {suite && <>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Enerji birimi" hint="Endeks ve totalReactEnergy">
                {(id) => <Select id={id} value={form.energy_unit} onChange={(e) => set({ energy_unit: e.target.value })}><option value="">Seçin</option><option>Wh</option><option>kWh</option></Select>}
              </Field>
              <Field label="Güç birimi" hint="totalActPower">
                {(id) => <Select id={id} value={form.power_unit} onChange={(e) => set({ power_unit: e.target.value })}><option value="">Seçin</option><option>W</option><option>kW</option></Select>}
              </Field>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Sağlıklı status" hint="Boşsa status'a bakılmaz." error={statusOk === undefined ? "Ör. 16#0000" : null}>{text("status_ok", { className: "font-mono", placeholder: "16#0000" })}</Field>
              <Field label="Endeks adresi" hint="Boşsa totalActEnergy.">{text("energy_address", { className: "font-mono", placeholder: "DB120,LREAL2538" })}</Field>
            </div>
            <p className="text-[13px] text-ink-2 sm:col-span-2">Birimleri analizörün ekranıyla karşılaştırarak seçin; yanlış birim tüketimi 1000 kat saptırır.</p>
          </>}
          <div className="grid grid-cols-4 gap-3">
            <Field label="Port">{text("port", { type: "number" })}</Field>
            <Field label="Rack">{text("rack", { type: "number" })}</Field>
            <Field label="Slot">{text("slot", { type: "number" })}</Field>
            <Field label="Okuma (sn)">{text("poll_s", { type: "number", min: 1, max: 60 })}</Field>
          </div>
        </fieldset>
        <Checkbox label="Aktif (pasif analizör okunmaz)" checked={form.is_active} onChange={(e) => set({ is_active: e.target.checked })} />
        <p className="text-[13px] text-ink-2">Değişiklikler, PLC konfigüratöründen Node-RED akışı dağıtılınca geçerli olur.</p>
      </div>
    </Dialog>
  );
}
