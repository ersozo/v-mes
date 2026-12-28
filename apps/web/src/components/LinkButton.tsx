import type { ReactNode } from "react";
import { Link } from "react-router";

/** İkincil düğme görünümünde sayfa bağlantısı. */
export function LinkButton({ to, icon, children }: { to: string; icon?: ReactNode; children: ReactNode }) {
  return <Link to={to} className="inline-flex h-9 items-center justify-center gap-2 rounded-lg border border-line bg-surface px-3.5 font-medium text-ink transition-colors hover:bg-surface-2">{icon}{children}</Link>;
}
