// API yanıt tipleri (apps/api ile uyumlu).

export type MachineState = "running" | "stopped" | "offline";
export type StateSource = "tag" | "counter";
export type ScrapSource = "plc" | "manual";
export type TagRole = "total_count" | "scrap_count" | "running" | "state_code" | "fault_code" | "alarm_bits" | "process";
/** Duruş nedeni renk paleti anahtarı (V004 CHECK kısıtıyla aynı) */
export type ReasonColor = "indigo" | "purple" | "magenta" | "pink" | "teal" | "cyan" | "brown" | "olive";

export interface Machine {
  id: number;
  line_id: number;
  code: string;
  name: string;
  is_active: boolean;
  state_source: StateSource;
  counter_idle_seconds: number;
  scrap_source: ScrapSource;
  sort_order: number;
  has_plc_config: boolean;
  edge_id: number | null;
  tag_count: number;
}

export interface Tag {
  name: string;
  address: string;
  role: TagRole;
  unit?: string | null;
  /** Seri istasyonlu makinelerde istasyon numarası (darboğaz analizi); OEE'yi etkilemez */
  station?: number | null;
  station_signal?: "running" | null;
}

export interface PlcConfig {
  protocol: "s7";
  edge_id: number | null;
  edge_code?: string;
  host: string;
  port: number;
  rack: number;
  slot: number;
  poll_ms: number;
  tags: Tag[];
  updated_at?: string;
  updated_by?: number | null;
  warnings?: string[];
}

export interface MachineDetail extends Machine {
  plc: PlcConfig | null;
}

/** Makineye bağlı kayıtlar (silme diyaloğu) */
export interface MachineUsage {
  state_intervals: number;
  counter_minutes: number;
  telemetry: number;
  downtimes: number;
  scrap_entries: number;
  orders: number;
  first_ts: string | null;
  last_ts: string | null;
  has_history: boolean;
  is_active: boolean;
  /** Pasifleştirmeden sonra verisiyle silmek için kalan bekleme (sn); 0 → silinebilir */
  purge_wait_seconds: number;
}

export interface Line {
  id: number;
  area_id: number;
  slug: string;
  name: string;
  sort_order: number;
  /** Tekil makine: tek makineli hat; ekranda hat seviyesi gösterilmez */
  is_standalone: boolean;
}

/** hubbox: makinenin yanındaki gateway; local: sunucudaki Node-RED, PLC'yi doğrudan okur (ARCHITECTURE §14.1) */
export type EdgeKind = "hubbox" | "local";

export const EDGE_KIND_LABEL: Record<EdgeKind, string> = { hubbox: "HUBBOX", local: "Sunucu (doğrudan)" };

export interface Edge {
  id: number;
  code: string;
  name: string;
  kind: EdgeKind;
  nodered_url: string;
  is_active: boolean;
  notes: string | null;
  created_at: string;
  machine_count: number;
  meter_count: number;
  machines: string[];
}

/** POST /api/plc/test — edge'in Node-RED'i üzerinden tek seferlik okuma */
export interface PlcTestResult {
  ok: boolean;
  edge: string;
  host: string;
  port: number;
  connected: boolean;
  status: string | null;
  duration_ms: number;
  tags: { name: string; address: string; value: number | boolean | string | null; read: boolean }[];
  errors: string[];
  diagnosis: { code: string; message: string } | null;
  cleanup_error: string | null;
}

export interface EdgeCheck {
  edge: string;
  url: string;
  kind: EdgeKind;
  ok: boolean;
  items: { status: "ok" | "warn" | "error"; text: string }[];
  node_red_version?: string;
  s7_version?: string;
  tabs?: { label: string; managed: boolean }[];
  existing_s7_endpoints?: { address: string; port: string; rack: string; slot: string; cycletime: string; variables: number }[];
}

export interface Site {
  id: number;
  slug: string;
  name: string;
  sort_order: number;
}

export interface Area {
  id: number;
  site_id: number;
  slug: string;
  name: string;
  sort_order: number;
}

export interface HierarchyArea extends Area {
  lines: (Line & { machines: Machine[] })[];
}

export interface Losses {
  availability_seconds: number;
  /** İş emirsiz üretilen adetlerin dilimindeki çalışma süresi; hızı bilinmediği için performansa girmez */
  unattributed_seconds: number;
  performance_seconds: number | null;
  quality_seconds: number | null;
  fully_productive_seconds: number | null;
}

export interface OeeMetrics {
  availability: number | null;
  performance: number | null;
  quality: number | null;
  oee: number | null;
  shift_seconds: number;
  planned_stop_seconds: number;
  no_data_seconds: number;
  planned_seconds: number;
  run_seconds: number;
  unplanned_downtime_seconds: number;
  changeover_seconds: number;
  unassigned_downtime_seconds: number;
  total_count: number;
  good_count: number;
  scrap_count: number;
  off_plan_count: number;
  unattributed_count: number;
  /** Veri kesintisinde üretilen, zamanı bilinmeyen adet (OEE dışı; üretim toplamlarında var) */
  gap_count: number;
  losses: Losses;
  machine_count: number;
  warnings: string[];
}

export interface Window {
  from: string;
  to: string;
  label: string;
  timezone: string;
}

export interface SeriesPoint extends OeeMetrics {
  label: string;
  from: string;
  to: string;
  machines?: (Pick<OeeMetrics, "availability" | "performance" | "quality" | "oee" | "total_count" | "planned_seconds" | "run_seconds"> & {
    machine_id: number;
    code: string;
  })[];
}

export interface OeeResponse {
  window: Window;
  summary: OeeMetrics;
  series: SeriesPoint[];
  machines?: (OeeMetrics & { machine_id: number; code: string; name: string; line_id: number; line_name: string })[];
  lines?: (OeeMetrics & { line_id: number; line_name: string })[];
}

export interface ParetoReason {
  reason_id: number | null;
  code: string | null;
  name: string;
  category: "unplanned" | "planned" | "changeover" | "unassigned";
  color: ReasonColor | null;
  seconds: number;
  count: number;
  share: number;
  cumulative_share: number;
}

export interface ParetoResponse {
  window: Window;
  total_seconds: number;
  reasons: ParetoReason[];
  /** Vardiya saatleri dışında kalan (rapora girmeyen) duruş süresi ve tamamen dışarıda kalan duruş sayısı */
  excluded_seconds: number;
  excluded_count: number;
}

export interface TimelineSegment {
  state: MachineState;
  from: string;
  to: string;
  open: boolean;
}

export interface TimelineDowntime {
  id: number;
  from: string;
  to: string;
  open: boolean;
  reason_id: number | null;
  reason: string | null;
  category: ParetoReason["category"];
  color: ReasonColor | null;
  note: string | null;
}

export interface TimelineResponse {
  window: Window;
  machines: {
    machine_id: number;
    code: string;
    name: string;
    segments: TimelineSegment[];
    downtimes: TimelineDowntime[];
    /** Makinenin vardiyası olan (planlı) zaman; dışı "plan dışı" */
    plan: { from: string; to: string }[];
    /** Yalnızca makinenin vardiyalarının molaları */
    breaks: { name: string; from: string; to: string }[];
  }[];
  shifts: { label: string; from: string; to: string; planned_stops: { name: string; from: string; to: string }[] }[];
}

export interface ProductionResponse {
  window: Window;
  /** gap_count: toplamın içindeki, veri kesintisinden sonra gelen (zamanı bilinmeyen) adet */
  series: { label: string; from: string; to: string; total_count: number; scrap_count: number; good_count: number; gap_count: number }[];
  totals: { total_count: number; scrap_count: number; good_count: number; gap_count: number };
}

export interface TelemetryResponse {
  window: Pick<Window, "from" | "to" | "label">;
  bucket_seconds: number;
  series: Record<string, { ts: string; avg: number; min: number; max: number; n: number }[]>;
}

export interface StationsResponse {
  window: Pick<Window, "from" | "to" | "label">;
  bucket_seconds: number;
  stations: {
    station: number;
    tag: string;
    run_ratio: number | null;
    samples: number;
    /** Koşu bitinin 1 olduğu toplam süre (sn) */
    run_seconds: number;
    /** Parça başına çalışma süresi = run_seconds ÷ parts; çok az parçada null */
    cycle_seconds: number | null;
    buckets: { ts: string; run_ratio: number; samples: number }[];
  }[];
  bottleneck_station: number | null;
  /** Dönemde makineden çıkan parça (total_count) */
  parts: number;
}

export interface LiveOee {
  window: Window;
  /** on_plan: bu vardiyada (pencerede) makine(ler)in planlı üretimi var mı */
  summary: Pick<OeeMetrics, "availability" | "performance" | "quality" | "oee" | "total_count" | "planned_seconds" | "run_seconds" | "unattributed_count"> & { on_plan: boolean };
  machines: (LiveOee["summary"] & { machine_id: number; code: string; scrap_count: number })[];
  /** Fabrika başına mevcut vardiya; birden çok fabrikada her biri kendi vardiyasıyla hesaplanır */
  sites: { site_id: number | null; site_name: string | null; window: Window; summary: LiveOee["summary"] }[];
}

export type OrderStatus = "planned" | "running" | "paused" | "done" | "cancelled";

export interface ProductionOrder {
  id: number;
  order_no: string;
  product_id: number;
  product_code: string;
  product_name: string;
  machine_id: number;
  machine_code: string;
  machine_name: string;
  target_qty: number;
  status: OrderStatus;
  created_at: string | null;
  started_at: string | null;
  ended_at: string | null;
  created_by: string | null;
  produced_qty: number;
  scrap_qty: number;
  good_qty: number;
  progress: number;
  ideal_cycle_seconds: number | null;
  remaining_ideal_seconds: number | null;
}

export interface Downtime {
  id: number;
  machine_id: number;
  machine_code: string;
  machine_name: string;
  line_id: number;
  start_ts: string;
  end_ts: string | null;
  duration_seconds: number;
  reason_id: number | null;
  reason_code: string | null;
  reason_name: string | null;
  category: ParetoReason["category"];
  reason_color: ReasonColor | null;
  note: string | null;
  assigned_by: string | null;
  assigned_at: string | null;
  open: boolean;
  /** Tamamen makinenin vardiyaları dışında: OEE/Pareto'ya girmez, neden beklenmez */
  off_plan: boolean;
  /** Nedeni kim atadı: PLC arıza kodundan otomatik veya operatör; neden boşsa null */
  reason_source: "plc" | "operator" | null;
  /** Duruş için seçilen PLC arıza kodu / alarm ID'si ve kod listesindeki metni */
  plc_fault_code: number | null;
  plc_fault_text: string | null;
}

export interface DowntimeReason {
  id: number;
  code: string;
  name: string;
  category: "unplanned" | "planned" | "changeover";
  parent_id: number | null;
  color: ReasonColor | null;
  is_active: boolean;
  sort_order: number;
}

export interface Product {
  id: number;
  code: string;
  name: string;
  is_active: boolean;
}

export interface Rate {
  product_id: number;
  machine_id: number;
  machine_code: string;
  ideal_cycle_seconds: string | number;
}

export interface PlannedStop {
  id?: number;
  name: string;
  start_local: string;
  duration_minutes: number;
}

export interface ShiftVersion {
  id: number;
  /** null → başlangıçtan beri */
  valid_from: string | null;
  start_local: string;
  end_local: string;
  days_mask: number;
  planned_stops: PlannedStop[];
}

/** Üst düzey saatler bugün geçerli (yoksa ilk gelecek) sürümündür */
export interface Shift {
  id: number;
  site_id: number;
  name: string;
  valid_from: string | null;
  start_local: string;
  end_local: string;
  days_mask: number;
  planned_stops: PlannedStop[];
  versions: ShiftVersion[];
}

/** Fabrikanın vardiyalarından seçilmiş adlı küme; boş → üretim yok */
export interface WorkPattern {
  id: number;
  site_id: number;
  name: string;
  sort_order: number;
  shift_ids: number[];
  in_use: boolean;
  /** Başlamış bir planda kullanıldı: vardiyaları değiştirilemez */
  locked: boolean;
}

/** Hat planı kaydı: [start_date, end_date] (yerel gün; end_date null → süresiz) */
export interface LinePlan {
  id: number;
  line_id: number;
  pattern_id: number;
  start_date: string;
  end_date: string | null;
  created_by: string | null;
  created_at: string;
}

export interface PlantSettings {
  timezone: string;
  min_downtime_seconds: number;
  raw_retention_days: number;
  edge_heartbeat_timeout_seconds: number;
  energy_inductive_limit_pct: number;
  energy_capacitive_limit_pct: number;
}

export interface UserRow {
  id: number;
  username: string;
  display_name: string | null;
  role: "admin" | "engineer" | "operator" | "viewer";
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
  /** Duruş ataması, hurda, iş emri vb. kaydı var → silinemez, pasifleştirilir */
  has_history: boolean;
}

export interface FlowDiff {
  added: string[];
  removed: string[];
  changed: string[];
  unchanged: string[];
  has_changes: boolean;
}

export interface EdgePlan {
  edge_id: number;
  code: string;
  name: string;
  url: string;
  kind: EdgeKind;
  machine_count: number;
  meter_count: number;
  error: string | null;
  rev: string | null;
  diff: FlowDiff | null;
  node_count: number;
}

export interface FlowPreview {
  edges: EdgePlan[];
  has_changes: boolean;
  unreachable: string[];
  warnings: string[];
}

export interface DeployResult {
  edge_id: number;
  code: string;
  status: "deployed" | "unchanged" | "failed" | "conflict";
  error?: string;
  rev?: string;
}

export interface Deployment {
  id: number;
  deployed_at: string;
  status: "success" | "partial" | "failed";
  summary: { diff?: FlowDiff | null; warnings?: string[] } | null;
  error: string | null;
  deployed_by: string | null;
  edge_code: string | null;
}

export interface OperatorView {
  machine: { id: number; code: string; name: string; scrap_source: ScrapSource };
  active_order: ProductionOrder | null;
  queue: ProductionOrder[];
  unassigned_downtimes: Downtime[];
  /** Son 8 saatte nedeni PLC arıza kodundan atanan duruşlar (düzeltme için) */
  plc_downtimes: Downtime[];
}

/** Duruşlarda görülen, bir nedene bağlı olmayan PLC kodu (makine detayı) */
export interface UnmappedFaultCode {
  code: number;
  plc_text: string | null;
  /** Kod listesinde var mı (yoksa yalnızca duruş kaydında görüldü) */
  listed: boolean;
  downtimes: number;
  unassigned: number;
  total_seconds: number;
  last_ts: string;
}

/** Makinenin PLC arıza kodu / alarm listesindeki bir satır (ARCHITECTURE §14.2) */
export interface FaultCode {
  code: number;
  plc_text: string | null;
  plc_group: string | null;
  /** Alarm bitinin mutlak adresi (DB10,X0.0); sayısal arıza kodunda null */
  bit_address: string | null;
  reason_id: number | null;
  /** false = uyarı; duruş nedeni olarak seçilmez */
  counts_as_stop: boolean;
  updated_at?: string | null;
  /** Son 30 günde bu kodla açılan duruşlar / bunlardan nedeni boş olanlar */
  downtimes?: number;
  unassigned?: number;
}

export interface FaultCodeList {
  codes: FaultCode[];
  /** Duruşlarda görülen ama listede olmayan kodlar (son 30 gün) */
  unlisted: { code: number; downtimes: number; total_seconds: number }[];
}

export interface FaultCodeImport {
  codes: FaultCode[];
  summary: { added: number; updated: number; unchanged: number; skipped: number; total: number; without_bit: number };
  warnings: string[];
  unresolved_tags: Record<string, number>;
}
