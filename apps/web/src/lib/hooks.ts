import { useEffect, useState } from "react";

/** Her `ms` milisaniyede bir yeniden çizim (canlı süre sayaçları için). */
export function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** Değer `ms` boyunca değişmeden kalınca döner (ör. tekerlekle yakınlaştırırken her adımda istek atılmasın). */
export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}
