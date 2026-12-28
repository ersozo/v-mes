import { CirclePause, CircleCheck, Hourglass, PlugZap, PowerOff, TriangleAlert, Unplug } from "lucide-react";
import type { ReactNode } from "react";
import type { MeterState } from "../lib/energy";
import { Badge } from "./ui";

export const METER_STATE: Record<MeterState, { label: string; tone: "good" | "warning" | "critical" | "neutral"; icon: ReactNode; help: string }> = {
  ok: { label: "Çalışıyor", tone: "good", icon: <CircleCheck className="size-3.5" aria-hidden />, help: "" },
  plc_offline: { label: "PLC'ye ulaşılamıyor", tone: "critical", icon: <PlugZap className="size-3.5" aria-hidden />, help: "V-MES, analizörü okuyan PLC'ye bağlanamıyor. PLC adresini, ağı ve edge durumunu kontrol edin." },
  comm_error: { label: "Analizör okunamıyor", tone: "critical", icon: <Unplug className="size-3.5" aria-hidden />, help: "PLC'ye bağlanılıyor ama PLC analizörle haberleşemiyor. Analizörün beslemesini ve Modbus bağlantısını kontrol edin." },
  off: { label: "Enerji yok / makine kapalı", tone: "neutral", icon: <PowerOff className="size-3.5" aria-hidden />, help: "Gerilim ve frekans 0, PLC de hata bildirmiyor: makine büyük olasılıkla kapalı. Makine çalışırken bu durum görünüyorsa analizörü kontrol edin." },
  stale: { label: "Ölçüm yenilenmiyor", tone: "warning", icon: <TriangleAlert className="size-3.5" aria-hidden />, help: "PLC yanıt veriyor ama DB_Energy güncellenmiyor. PLC programının UpdateCount değerini artırdığını kontrol edin." },
  no_data: { label: "Veri gelmedi", tone: "neutral", icon: <Hourglass className="size-3.5" aria-hidden />, help: "Bu analizörden henüz veri gelmedi. Node-RED akışını dağıttığınızdan emin olun." },
  inactive: { label: "Pasif", tone: "neutral", icon: <CirclePause className="size-3.5" aria-hidden />, help: "Analizör pasif; okunmuyor." },
};

export function MeterBadge({ state }: { state: MeterState }) {
  const s = METER_STATE[state];
  return <Badge tone={s.tone}>{s.icon}{s.label}</Badge>;
}
