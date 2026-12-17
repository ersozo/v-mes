import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Download, FileUp } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Button, Card, ErrorBox, Table } from "./ui";
import { api, download } from "../lib/api";

/** Tanım dosyası (ARCHITECTURE §7.3): kurulumun tanımlarını dışa aktarma ve boş kuruluma içe aktarma. Yalnızca yönetici. */

interface ImportReport {
  valid: boolean;
  errors: string[];
  blocking: Record<string, number>;
  blocking_message: string | null;
  summary: Record<string, number>;
  applied: boolean;
}

const SUMMARY_LABEL: Record<string, string> = {
  sites: "Fabrika", areas: "Alan", lines: "Hat / tekil makine", machines: "Makine", tags: "Tag", fault_codes: "Arıza / alarm kodu",
  edges: "Edge", shifts: "Vardiya", work_patterns: "Çalışma düzeni", plans: "Hat planı kaydı", downtime_reasons: "Duruş nedeni", products: "Ürün",
};

function stamp(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
}

export function TanimDosyasi() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const exportAll = useMutation({ mutationFn: () => download("/api/admin/tanimlar/export", `vmes-tanimlar-${stamp()}.json`) });
  const send = (apply: boolean) => {
    const fd = new FormData();
    fd.append("file", file!);
    return api<ImportReport>(`/api/admin/tanimlar/import${apply ? "?apply=true" : ""}`, { method: "POST", body: fd });
  };
  const preview = useMutation({ mutationFn: () => send(false) });
  const apply = useMutation({ mutationFn: () => send(true), onSuccess: (r) => { if (r.applied) void qc.invalidateQueries(); } });
  const report = apply.data ?? preview.data;

  const pick = (f: File | null) => {
    setFile(f);
    preview.reset();
    apply.reset();
    if (f) setTimeout(() => preview.mutate(), 0);
  };

  return (
    <div className="grid max-w-4xl gap-4">
      <Card className="p-5">
        <h2 className="mb-1 font-semibold">Dışa aktar</h2>
        <p className="mb-3 text-ink-2">
          Fabrika–alan–hat–makine hiyerarşisi, edge'ler, PLC konfigürasyonları ve tag'ler, arıza/alarm kodu listeleri, vardiyalar ve çalışma
          düzenleri, hat planı, duruş nedenleri, ürünler ve çevrim süreleri ile fabrika ayarları tek bir JSON dosyasına yazılır. Kullanıcılar
          ve üretim verisi dosyaya girmez. Dosyada PLC IP adresleri bulunur; güvenli bir yerde saklayın.
        </p>
        {exportAll.error && <div className="mb-3"><ErrorBox error={exportAll.error} /></div>}
        <Button variant="primary" icon={<Download className="size-4" />} loading={exportAll.isPending} onClick={() => exportAll.mutate()}>
          Tanımları dışa aktar
        </Button>
      </Card>

      <Card className="p-5">
        <h2 className="mb-1 font-semibold">İçe aktar (boş kurulum)</h2>
        <p className="mb-3 text-ink-2">
          Veritabanı sıfırlandıktan sonra tanımları geri yüklemek için. Yalnızca hiç alan, edge, vardiya, ürün veya duruş nedeni tanımlanmamış
          bir kuruluma yapılır. Dosya önce doğrulanır; hata varsa hiçbir şey yazılmaz. İçe aktarma akışları dağıtmaz.
        </p>
        <label className="flex cursor-pointer items-center gap-2 rounded-md border border-dashed border-line px-3 py-2.5 hover:bg-surface-2">
          <FileUp className="size-4 text-muted" />
          <span className="flex-1 text-ink-2">{file ? file.name : "Tanım dosyasını (.json) seçin"}</span>
          <input type="file" accept=".json,application/json" className="sr-only" aria-label="Tanım dosyası"
            onChange={(e) => pick(e.target.files?.[0] ?? null)} />
        </label>

        {(preview.error || apply.error) && <div className="mt-3"><ErrorBox error={preview.error ?? apply.error} /></div>}
        {preview.isPending && <p className="mt-3 text-ink-2" role="status">Dosya doğrulanıyor…</p>}

        {report && (
          <div className="mt-4 space-y-3">
            {Object.keys(report.summary).length > 0 && (
              <Table>
                <thead><tr><th>Dosyadaki kayıtlar</th><th className="text-right">Adet</th></tr></thead>
                <tbody className="tabular">
                  {Object.entries(report.summary).filter(([, n]) => n > 0).map(([k, n]) => (
                    <tr key={k}><td>{SUMMARY_LABEL[k] ?? k}</td><td className="text-right">{n}</td></tr>
                  ))}
                </tbody>
              </Table>
            )}
            {report.errors.length > 0 && (
              <div>
                <p className="mb-1 font-medium text-danger">Dosyada {report.errors.length} hata var; düzeltip yeniden seçin:</p>
                <ul className="max-h-64 space-y-1 overflow-y-auto text-[13px]">
                  {report.errors.map((e, i) => <li key={i} className="flex gap-2 text-danger"><AlertTriangle className="mt-0.5 size-4 shrink-0" />{e}</li>)}
                </ul>
              </div>
            )}
            {report.blocking_message && (
              <p className="flex gap-2 text-danger"><AlertTriangle className="mt-0.5 size-4 shrink-0" />{report.blocking_message}</p>
            )}
            {report.applied ? (
              <p className="flex gap-2 text-success" role="status">
                <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                <span>İçe aktarıldı. Sıradaki adım: <Link className="underline" to="/configurator">PLC konfigüratöründe</Link> edge'leri kontrol edip <b>Tümünü dağıt</b>.</span>
              </p>
            ) : report.valid && (
              <div className="flex items-center justify-between gap-3">
                <p className="flex gap-2 text-success"><CheckCircle2 className="mt-0.5 size-4 shrink-0" />Dosya geçerli ve kurulum boş.</p>
                <Button variant="primary" loading={apply.isPending} onClick={() => apply.mutate()}>İçe aktar</Button>
              </div>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}
