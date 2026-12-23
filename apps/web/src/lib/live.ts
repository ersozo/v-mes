// Socket.io canlı veri deposu (ingestion). Bileşenler useSyncExternalStore ile abone olur.
import { useRef, useSyncExternalStore } from "react";
import { io, type Socket } from "socket.io-client";
import { getAccessToken, onAuthChange, refreshSession } from "./api";
import type { MachineState } from "./types";

export interface LiveMachine {
  machine_id: number;
  code: string;
  line_id?: number;
  state: MachineState | null;
  since: string | null;
  last_ts: string | null;
  downtime_start: string | null;
  tags: Record<string, number>;
  tags_ts: string | null;
  /** Son ~10 dakikalık toplam sayaç örnekleri ("Toplam sayaç" rolündeki tag; anlık hız ve çevrim için) */
  counts: { t: number; v: number }[];
}

interface LiveState {
  connected: boolean;
  machines: Record<number, LiveMachine>;
  edges: Record<string, boolean>;
  /** edge_id → saat kayması (sn; pozitif = edge geride) */
  edgeSkew: Record<string, number | null>;
  /** Her duruş açılıp kapandığında artar (sorguları tazelemek için) */
  downtimeVersion: number;
}

let state: LiveState = { connected: false, machines: {}, edges: {}, edgeSkew: {}, downtimeVersion: 0 };
const subs = new Set<() => void>();
let socket: Socket | null = null;

function set(update: (s: LiveState) => LiveState): void {
  state = update(state);
  subs.forEach((fn) => fn());
}

function blank(id: number, code: string): LiveMachine {
  return { machine_id: id, code, state: null, since: null, last_ts: null, downtime_start: null, tags: {}, tags_ts: null, counts: [] };
}

function patchMachine(id: number, code: string, patch: Partial<LiveMachine>): void {
  set((s) => ({ ...s, machines: { ...s.machines, [id]: { ...(s.machines[id] ?? blank(id, code)), ...patch } } }));
}

function connect(token: string): void {
  socket?.close();
  socket = io({ path: "/socket.io", transports: ["websocket"], auth: (cb) => cb({ token: getAccessToken() ?? token }) });

  socket.on("connect", () => {
    set((s) => ({ ...s, connected: true }));
    socket?.emit("subscribe", { room: "plant" });
  });
  socket.on("disconnect", () => set((s) => ({ ...s, connected: false })));
  socket.on("connect_error", async (err) => {
    set((s) => ({ ...s, connected: false }));
    // Ağ/sunucu hatasında socket.io kendisi yeniden dener (socket.active). Sunucu bağlantıyı reddettiyse
    // (ör. ingestion yeniden başladığında token'ın süresi dolmuştu) kendiliğinden denemez: token yenilenip
    // elle yeniden bağlanılır. Oturum yenilenemezse onAuthChange soketi kapatır.
    if (err.message !== "unauthorized") return;
    const s = socket;
    const retry = async (): Promise<void> => {
      if (!s || s !== socket || s.active) return;
      const session = await refreshSession();
      if (s !== socket) return;
      if (session) setTimeout(() => s === socket && !s.active && s.connect(), 2000);
      // API geçici olarak yanıt vermedi (oturum hâlâ açık): bir süre sonra tekrar dene
      else if (getAccessToken()) setTimeout(() => void retry(), 10_000);
    };
    await retry();
  });

  socket.on("snapshot", (snap: { machines: Omit<LiveMachine, "tags" | "tags_ts" | "counts">[]; edges: { edge_id: string; online: boolean; skew_seconds: number | null }[]; telemetry: Record<string, { ts: string; tags: Record<string, number> }> }) => {
    set((s) => {
      const machines = { ...s.machines };
      for (const m of snap.machines) {
        const t = snap.telemetry[m.machine_id];
        machines[m.machine_id] = { ...(machines[m.machine_id] ?? blank(m.machine_id, m.code)), ...m, tags: t?.tags ?? {}, tags_ts: t?.ts ?? null };
      }
      return {
        ...s,
        machines,
        edges: Object.fromEntries(snap.edges.map((e) => [e.edge_id, e.online])),
        edgeSkew: Object.fromEntries(snap.edges.map((e) => [e.edge_id, e.skew_seconds])),
      };
    });
  });

  // total_count: ingestion'ın "Toplam sayaç" rolündeki tag'den verdiği değer (tag adı makineye göre değişir)
  socket.on("telemetry", (t: { machine_id: number; code: string; ts: string; tags: Record<string, number>; total_count?: number | null }) => {
    const prev = state.machines[t.machine_id];
    const now = new Date(t.ts).getTime();
    const total = t.total_count ?? null;
    const counts = [...(prev?.counts ?? []), ...(total !== null ? [{ t: now, v: total }] : [])].filter(
      (c) => now - c.t <= 600_000,   // yavaş makinelerde de çevrim ölçülebilsin (bkz. lib/cycle.ts)
    );
    patchMachine(t.machine_id, t.code, { tags: t.tags, tags_ts: t.ts, last_ts: t.ts, counts });
  });

  socket.on("state", (e: { machine_id: number; code: string; state: MachineState; since: string }) => {
    patchMachine(e.machine_id, e.code, { state: e.state, since: e.since, ...(e.state === "running" ? { downtime_start: null } : {}) });
  });
  socket.on("downtime_opened", (e: { machine_id: number; code: string; start: string }) => {
    patchMachine(e.machine_id, e.code, { downtime_start: e.start });
    set((s) => ({ ...s, downtimeVersion: s.downtimeVersion + 1 }));
  });
  socket.on("downtime_closed", (e: { machine_id: number; code: string }) => {
    patchMachine(e.machine_id, e.code, { downtime_start: null });
    set((s) => ({ ...s, downtimeVersion: s.downtimeVersion + 1 }));
  });
  socket.on("edge", (e: { edge_id: string; online: boolean; removed?: boolean }) =>
    set((s) => {
      if (!e.removed) return { ...s, edges: { ...s.edges, [e.edge_id]: e.online } };
      // Kullanılmayan edge unutuldu (ör. kodu değişen eski HUBBOX akışı): uyarıdan çıkar
      const { [e.edge_id]: _gone, ...edges } = s.edges;
      const { [e.edge_id]: _skew, ...edgeSkew } = s.edgeSkew;
      return { ...s, edges, edgeSkew };
    }),
  );
  socket.on("edge_clock", (e: { edge_id: string; skew_seconds: number }) => set((s) => ({ ...s, edgeSkew: { ...s.edgeSkew, [e.edge_id]: e.skew_seconds } })));
}

onAuthChange((user, token) => {
  if (user && token) {
    if (!socket) connect(token);
    // Sunucunun reddettiği soket kendiliğinden denemez; oturum yenilenince yeniden bağlan
    else if (!socket.connected && !socket.active) socket.connect();
  } else {
    socket?.close();
    socket = null;
    set(() => ({ connected: false, machines: {}, edges: {}, edgeSkew: {}, downtimeVersion: 0 }));
  }
});

const subscribe = (fn: () => void) => {
  subs.add(fn);
  return () => {
    subs.delete(fn);
  };
};

/** Seçici sonucu, depo (ve `key`) değişmediği sürece önbellekten döner; yeni dizi/nesne üreten seçiciler güvenlidir.
 *  Seçici bir prop'a bağlıysa (ör. makine id) onu `key` olarak verin. */
export function useLive<T>(selector: (s: LiveState) => T, key: unknown = null): T {
  const cache = useRef<{ state: LiveState; key: unknown; value: T } | null>(null);
  return useSyncExternalStore(subscribe, () => {
    if (cache.current?.state !== state || cache.current.key !== key) cache.current = { state, key, value: selector(state) };
    return cache.current.value;
  });
}

