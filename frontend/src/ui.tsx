import { UseQueryResult } from "@tanstack/react-query";
import { createContext, ReactNode, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { ApiError } from "./api";
import type { Me } from "./types";

export const MeContext = createContext<Me | null>(null);
export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("not signed in");
  return me;
}
export const can = (me: Me, capability: string) => me.capabilities.includes(capability);

// ---------- page states ----------
export function Loading({ label = "Loading" }: { label?: string }) {
  return <div className="state" role="status" aria-live="polite"><span className="spinner" aria-hidden="true" />{label}…</div>;
}

export function Empty({ title, hint, children }: { title: string; hint?: string; children?: ReactNode }) {
  return (
    <div className="state state-empty">
      <p className="state-title">{title}</p>
      {hint && <p>{hint}</p>}
      {children}
    </div>
  );
}

export function Denied({ what = "this page" }: { what?: string }) {
  return (
    <div className="state state-denied" role="alert">
      <p className="state-title">You do not have access to {what}</p>
      <p>Your role or station assignment does not include it. If you need it for your work, ask an administrator to update your permissions.</p>
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const e = error as ApiError;
  if (e?.status === 403) return <Denied what="this information" />;
  return (
    <div className="state state-error" role="alert">
      <p className="state-title">{e?.status === 404 ? "Not found" : "This could not be loaded"}</p>
      <p>{e?.message ?? "Unexpected error."}</p>
      {onRetry && e?.status !== 404 && <button className="btn" onClick={onRetry}>Try again</button>}
    </div>
  );
}

export function QueryState<T>({ q, children, loading }: { q: UseQueryResult<T>; children: (data: T) => ReactNode; loading?: string }) {
  if (q.isPending) return <Loading label={loading} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return <>{children(q.data)}</>;
}

// ---------- status ----------
const TONES: Record<string, [string, string]> = {
  DRAFT: ["neutral", "Not verified"], SUBMITTED: ["info", "Waiting for manager"], RETURNED: ["warn", "Returned"],
  FLIGHT_VERIFIED: ["good", "Verified"],
  RECEIVED: ["neutral", "Awaiting matching"], IN_REVIEW: ["info", "In review"], VERIFIED: ["info", "Verified"],
  APPROVED: ["good", "Approved"], HANDED_OFF: ["done", "Sent to Finance"],
  OPEN: ["bad", "Open"], RESOLVED: ["good", "Resolved"],
  PENDING: ["neutral", "Preparing file"], READY: ["good", "Ready"], FAILED: ["bad", "Failed"],
  QUEUED: ["neutral", "Queued"], RUNNING: ["info", "Running"], SUCCEEDED: ["good", "Succeeded"],
  RETIRED: ["neutral", "Retired"], ACTIVE: ["good", "Active"], INACTIVE: ["neutral", "Inactive"],
};
/** Status is always written out; the colour and mark only reinforce the text. */
export function Status({ value, label }: { value: string; label?: string }) {
  const [tone, text] = TONES[value] ?? ["neutral", value];
  return <span className={`status status-${tone}`}><span className="status-mark" aria-hidden="true" />{label ?? text}</span>;
}

export const EXCEPTION_LABEL: Record<string, string> = {
  NO_FLIGHT_RECORD: "No station record", NOT_VERIFIED: "Not verified by sector manager",
  SERVICE_NOT_USED: "Confirmed not used", QUOTATION_REQUIRED: "Quotation required",
  NO_APPROVED_RATE: "No approved rate", QUANTITY_MISMATCH: "Quantity mismatch", AMOUNT_VARIANCE: "Amount variance",
  DUPLICATE_BILLING: "Duplicate billing",
};
export const RESOLUTION_LABEL: Record<string, string> = {
  ACCEPT_EXPECTED: "Pay expected amount", OVERRIDE_ACCEPT_BILLED: "Override: pay billed amount", REJECT_LINE: "Reject line (pay nothing)",
};

// ---------- dialog ----------
export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const d = ref.current!;
    if (!d.open) d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog ref={ref} className={wide ? "dialog dialog-wide" : "dialog"} aria-labelledby={id}
            onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <header className="dialog-head">
        <h2 id={id}>{title}</h2>
        <button className="btn btn-quiet" onClick={onClose} aria-label="Close dialog">Close</button>
      </header>
      <div className="dialog-body">{children}</div>
    </dialog>
  );
}

export function ReasonDialog({ title, label, confirm, onSubmit, onClose, hint }: {
  title: string; label: string; confirm: string; hint?: string;
  onSubmit: (text: string) => Promise<unknown>; onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (text.trim().length < 5) { setError("Enter at least 5 characters so the next person understands why."); return; }
    setBusy(true);
    try { await onSubmit(text.trim()); onClose(); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  };
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit} noValidate>
        {hint && <p className="muted">{hint}</p>}
        <Field label={label} error={error}>
          {(p) => <textarea {...p} rows={4} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} autoFocus />}
        </Field>
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Working…" : confirm}</button>
        </div>
      </form>
    </Dialog>
  );
}

export function Field({ label, error, hint, children }: {
  label: string; error?: string; hint?: string;
  children: (props: { id: string; "aria-invalid"?: boolean; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  const describedBy = error ? id + "-e" : hint ? id + "-h" : undefined;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({ id, "aria-invalid": error ? true : undefined, "aria-describedby": describedBy })}
      {hint && !error && <p className="field-hint" id={id + "-h"}>{hint}</p>}
      {error && <p className="field-error" id={id + "-e"} role="alert">{error}</p>}
    </div>
  );
}

// ---------- toasts ----------
type Toast = { id: number; text: string; tone: "good" | "bad" };
const ToastContext = createContext<(text: string, tone?: "good" | "bad") => void>(() => undefined);
export const useToast = () => useContext(ToastContext);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: "good" | "bad" = "good") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "bad" ? 9000 : 4500);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.tone}`}>
            <strong>{t.tone === "bad" ? "Problem: " : "Done: "}</strong>{t.text}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function Pager({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  return (
    <nav className="pager" aria-label="Pages">
      <span>{from}–{Math.min(total, page * pageSize)} of {total}</span>
      <button className="btn" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span>Page {page} of {pages}</span>
      <button className="btn" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}


/** Decorative scene behind the sign-in heading: mountain ranges at dusk in three depth layers that turn
 * slightly with the pointer, and an aircraft climbing out. Purely visual; hidden from assistive technology. */
export function AuthScene() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const move = (e: PointerEvent) => {
      const el = ref.current;
      if (!el) return;
      el.style.setProperty("--mx", String((e.clientX / window.innerWidth - 0.5) * 2));
      el.style.setProperty("--my", String((e.clientY / window.innerHeight - 0.5) * 2));
    };
    window.addEventListener("pointermove", move);
    return () => window.removeEventListener("pointermove", move);
  }, []);
  const stars = [[30, 22], [78, 60], [120, 18], [166, 74], [210, 30], [262, 56], [300, 14], [344, 44], [372, 86], [52, 104], [236, 110], [150, 120]];
  return (
    <div className="scene" ref={ref} aria-hidden="true">
      <div className="scene-stage">
        <svg className="stars" viewBox="0 0 400 140" preserveAspectRatio="none">
          {stars.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={i % 3 ? 1 : 1.5} fill="#fff" opacity=".8" />)}
        </svg>
        <div className="sun" />
        <svg className="far" viewBox="0 0 400 180">
          <path d="M0 180V120l40-38 30 26 48-62 40 50 34-30 46 44 38-56 44 52 40-30 40 40v64z" fill="#3c6fa6" opacity=".75" />
          <path d="m118 46 14 18-9 4-6-7-8 9zM276 54l12 15-8 3-5-6-7 8z" fill="#eaf2fb" opacity=".9" />
        </svg>
        <svg className="mid" viewBox="0 0 400 150">
          <path d="M0 150V96l52-50 34 34 42-58 50 62 30-26 52 50 44-46 96 74v14z" fill="#1d4a80" />
          <path d="m128 22 16 22-10 5-7-9-10 12zM52 46l12 13-8 4-5-5-8 7z" fill="#f4f8fd" />
        </svg>
        <svg className="near" viewBox="0 0 400 110">
          <path d="M0 110V70l44-30 40 28 56-48 54 56 40-24 60 40 50-30 56 38v10z" fill="#0b2748" />
        </svg>
        <svg className="plane" viewBox="0 0 86 30">
          <path d="M2 17h52l10-11h6l-5 11h13c4 0 6 2 6 3s-2 3-6 3H52L40 29h-6l7-6H14l-5 4H5l3-6-6-1z" fill="#fff" />
          <path d="M60 17h18" stroke="#f5b301" strokeWidth="2" />
        </svg>
      </div>
    </div>
  );
}
