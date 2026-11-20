// Canlı çevrim süresi ve hız: toplam sayacın son örneklerinden (canlı akışta ~10 dakika tutulur).
//
// İlk/son örnek farkı yerine sayacın ARTTIĞI anlar kullanılır: 19 sn'lik bir makinede 2 dakikada ~6 parça çıkar ve
// pencerenin bir parçaya denk gelip gelmemesi ±1 adet (çevrimde 17–24 sn) oynatırdı. Artış anları arasındaki
// süre / parça sayısı ise okuma periyodu (≈1 sn) hassasiyetindedir; hız çevrimden türetilir, ikisi tutarlıdır.

export interface CountSample {
  t: number;   // ms (edge zaman damgası)
  v: number;   // toplam sayaç değeri
}

export interface LiveCycle {
  cycleSeconds: number;
  perMinute: number;
}

/** Ölçüm son artıştan geriye bu kadar süredeki artışlarla yapılır; ama yavaş makinede en az MIN_RISES artış kullanılır. */
const RECENT_MS = 120_000;
const MIN_RISES = 3;
/** Bu kadar süre (normal çevrimin katı) artış yoksa makine durmuş sayılır, eski değer gösterilmez. */
const STALE_FACTOR = 3;
const STALE_MIN_SECONDS = 30;

export function liveCycle(samples: CountSample[] | undefined, now = Date.now()): LiveCycle | null {
  const c = samples ?? [];
  if (c.length < 2) return null;
  // Sayaç sıfırlandı/taştıysa yalnızca sonrası kullanılır
  let start = 0;
  for (let i = 1; i < c.length; i++) if (c[i]!.v < c[i - 1]!.v) start = i;
  const rises: CountSample[] = [];
  for (let i = start + 1; i < c.length; i++) if (c[i]!.v > c[i - 1]!.v) rises.push(c[i]!);
  if (rises.length < 2) return null;
  const last = rises[rises.length - 1]!;
  // Hızlı makinede son 2 dakika (güncel kalsın), yavaş makinede (ör. 60 sn+ çevrim) en az son 3 artış
  const recent = rises.filter((r) => last.t - r.t <= RECENT_MS);
  const used = recent.length >= MIN_RISES ? recent : rises.slice(-MIN_RISES);
  const first = used[0]!;
  const parts = last.v - first.v;
  const seconds = (last.t - first.t) / 1000;
  if (parts <= 0 || seconds <= 0) return null;
  const cycleSeconds = seconds / parts;
  // Son artıştan bu yana geçen süre: son örnek ya da şimdiki zaman (örnek gelmiyorsa)
  const idle = (Math.max(c[c.length - 1]!.t, now) - last.t) / 1000;
  if (idle > Math.max(STALE_FACTOR * cycleSeconds, STALE_MIN_SECONDS)) return null;
  return { cycleSeconds, perMinute: 60 / cycleSeconds };
}
