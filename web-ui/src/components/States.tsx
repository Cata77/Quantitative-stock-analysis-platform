import { useEffect, useState, type DependencyList, type ReactNode } from "react";
import { ApiError } from "../api/client";

export function Loading({ label = "Se încarcă…", rows = 4 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="stack">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ width: `${90 - i * 12}%` }} />)}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const api = error instanceof ApiError ? error : null;
  const title = api?.kind === "unavailable" || api?.kind === "network" ? "Serviciu indisponibil"
    : api?.kind === "not-found" ? "Nu am găsit datele" : api?.kind === "forbidden" ? "Acces refuzat" : "A apărut o eroare";
  return (
    <div className="card state" role="alert">
      <h2>{title}</h2>
      <p>{api?.message ?? "Încearcă din nou."}</p>
      {onRetry && api?.kind !== "not-found" && <button className="button" onClick={onRetry}>Reîncearcă</button>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="card state">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

export interface Async<T> {
  data: T | undefined;
  error: unknown;
  loading: boolean;
  reload: () => void;
}

/** Loads on dependency change; a late response of an older request never overwrites a newer one. */
export function useAsync<T>(load: () => Promise<T>, deps: DependencyList): Async<T> {
  const [state, setState] = useState<{ data?: T; error?: unknown; loading: boolean }>({ loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let current = true;
    setState((s) => ({ data: s.data, loading: true }));
    load().then((data) => current && setState({ data, loading: false }),
      (error) => current && setState({ error, loading: false }));
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data: state.data, error: state.error, loading: state.loading, reload: () => setTick((t) => t + 1) };
}
