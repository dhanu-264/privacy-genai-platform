import { AlertTriangle, CheckCircle2, Inbox, Loader2, ShieldAlert, XCircle } from "lucide-react";
import { FormEvent, ReactNode, useState } from "react";

export const Page = ({ title, subtitle, actions, children }: { title: string; subtitle?: string; actions?: ReactNode; children: ReactNode }) => (
  <div className="space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {subtitle && <p className="text-sm text-slate-500 dark:text-gray-400">{subtitle}</p>}
      </div>
      {actions}
    </div>
    {children}
  </div>
);

export const Card = ({ title, actions, children, className = "" }: { title?: string; actions?: ReactNode; children: ReactNode; className?: string }) => (
  <section className={`card min-w-0 ${className}`}>
    {title && (
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        {actions}
      </div>
    )}
    {children}
  </section>
);

export const Stat = ({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) => (
  <div className="card">
    <div className="text-xs font-medium text-slate-500 dark:text-gray-400">{label}</div>
    <div className="mt-1 text-2xl font-semibold">{value}</div>
    {hint && <div className="text-xs text-slate-500 dark:text-gray-400">{hint}</div>}
  </div>
);

export const Empty = ({ children }: { children: ReactNode }) => (
  <div className="flex flex-col items-center gap-2 py-8 text-center text-sm text-slate-500 dark:text-gray-400">
    <Inbox className="h-6 w-6" /> {children}
  </div>
);

export const ErrorNote = ({ message }: { message?: string }) =>
  message ? (
    <div role="alert" className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
      <AlertTriangle className="h-4 w-4 shrink-0" /> {message}
    </div>
  ) : null;

export const Loading = () => (
  <div className="flex items-center justify-center gap-2 py-10 text-sm text-slate-500">
    <Loader2 className="h-4 w-4 animate-spin" /> Loading…
  </div>
);

export function Async<T>({ state, children }: { state: { data?: T; error?: string; loading: boolean }; children: (data: T) => ReactNode }) {
  return (
    <>
      <ErrorNote message={state.error} />
      {state.data ? children(state.data) : state.loading ? <Loading /> : null}
    </>
  );
}

const TONES: Record<string, [string, typeof CheckCircle2]> = {
  good: ["text-green-700 bg-green-50 dark:bg-green-950 dark:text-green-300", CheckCircle2],
  bad: ["text-red-700 bg-red-50 dark:bg-red-950 dark:text-red-300", XCircle],
  warn: ["text-amber-800 bg-amber-50 dark:bg-amber-950 dark:text-amber-300", ShieldAlert],
};
export function Badge({ value }: { value: string }) {
  const tone = ["success", "available", "authenticated", "allowed", "clean", "active", "ok"].includes(value)
    ? "good" : ["failed", "unavailable", "revoked", "inactive"].includes(value) ? "bad"
    : ["blocked", "detected", "disabled", "unknown", "simulated"].includes(value) || value.includes("exceeded") ? "warn" : null;
  const [cls, Icon] = tone ? TONES[tone] : ["bg-slate-100 text-slate-700 dark:bg-gray-800 dark:text-gray-300", null];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>
      {Icon && <Icon className="h-3 w-3" />} {value.replace(/_/g, " ")}
    </span>
  );
}

export function Table({ head, rows, empty = "Nothing to show yet.", onRow }: { head: string[]; rows: ReactNode[][]; empty?: string; onRow?: (i: number) => void }) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-slate-500 dark:text-gray-400">
          <tr>{head.map((h) => <th key={h} className="whitespace-nowrap px-2 py-1.5 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} onClick={onRow && (() => onRow(i))}
              className={`border-t border-slate-100 dark:border-gray-800 ${onRow ? "cursor-pointer hover:bg-slate-50 dark:hover:bg-gray-800" : ""}`}>
              {r.map((c, j) => <td key={j} className="px-2 py-1.5 align-middle">{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <label className="block min-w-0"><span className="label">{label}</span>{children}</label>
);

/** A form whose submit errors are shown inline. */
export function Form({ onSubmit, submit, children, className = "" }: { onSubmit: (data: Record<string, string>) => Promise<unknown>; submit: string; children: ReactNode; className?: string }) {
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  async function handle(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setBusy(true);
    setError(undefined);
    try {
      await onSubmit(Object.fromEntries(new FormData(form)) as Record<string, string>);
      form.reset();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={handle} className="space-y-2">
      <div className={className || "grid gap-2 sm:grid-cols-2 lg:grid-cols-4"}>{children}</div>
      <ErrorNote message={error} />
      <button className="btn" disabled={busy}>{busy && <Loader2 className="h-4 w-4 animate-spin" />}{submit}</button>
    </form>
  );
}

export function useAction() {
  const [error, setError] = useState<string>();
  const run = (fn: () => Promise<unknown>) => async () => {
    setError(undefined);
    try { await fn(); } catch (e) { setError((e as Error).message); }
  };
  return { error, run };
}
