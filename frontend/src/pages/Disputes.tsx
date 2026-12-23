import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api, money, qs, saveBlob } from "../api";
import { Dialog, ErrorState, Field, Loading, useToast } from "../ui";

/* Disputes and credit notes: a line of an uploaded invoice disputed with the agent, followed until it is credited,
   rejected or withdrawn. Raised from the reconciliation page; followed here and at the bottom of that page. */

export type Dispute = { id: string; upload_id: string; station: { id: string; code: string }; kind: string; kind_label: string;
  invoice_no: string; line: string; currency: string; amount: string; reason: string; status: string; status_label: string;
  raised_on: string | null; agent_reply: string; credit_note_no: string; credit_amount: string | null; credit_date: string | null;
  created_by: string; created_at: string; updated_by: string; updated_at: string | null; age_days: number | null };
type Totals = { currency: string; disputed: string; open: string; recovered: string; count: number; open_count: number };

export const STATUS_LABEL: Record<string, string> = { OPEN: "Open", RAISED: "Raised with the agent", ACCEPTED: "Accepted, credit expected",
  CREDITED: "Credited", REJECTED: "Rejected by the agent", WITHDRAWN: "Withdrawn" };
const NEXT: Record<string, string[]> = { OPEN: ["RAISED", "WITHDRAWN"], RAISED: ["ACCEPTED", "CREDITED", "REJECTED", "WITHDRAWN"],
  ACCEPTED: ["CREDITED", "REJECTED"], REJECTED: ["RAISED", "WITHDRAWN"], CREDITED: [], WITHDRAWN: ["OPEN"] };
const day = (iso: string | null) => iso ? new Date(iso.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "";

export function StatusChip({ s }: { s: string }) {
  return <span className={`dp-chip dp-${s.toLowerCase()}`}>{STATUS_LABEL[s] ?? s}</span>;
}

/** Raise a dispute on a line of an uploaded invoice. */
export function NewDispute({ uploads, line, amount, reason, onClose, onDone }: {
  uploads: { id: string; invoice_no: string; file_name: string }[]; line: string; amount: string; reason: string;
  onClose: () => void; onDone: () => void;
}) {
  const [v, setV] = useState({ upload_id: uploads[0]?.id ?? "", line, amount, reason });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  return (
    <Dialog title="Dispute this line with the agent" onClose={onClose}>
      <form onSubmit={async (e) => {
        e.preventDefault(); setBusy(true); setErr("");
        try { await api.post("/disputes", v); toast("Dispute opened."); onDone(); onClose(); }
        catch (x) { setErr((x as ApiError).message); } finally { setBusy(false); }
      }}>
        {uploads.length > 1 && <Field label="Invoice">{(p) => <select {...p} value={v.upload_id} onChange={(e) => setV({ ...v, upload_id: e.target.value })}>
          {uploads.map((u) => <option key={u.id} value={u.id}>{u.invoice_no || u.file_name}</option>)}</select>}</Field>}
        <Field label="Line">{(p) => <input {...p} required maxLength={200} value={v.line} onChange={(e) => setV({ ...v, line: e.target.value })} />}</Field>
        <Field label="Amount disputed" hint="Prefilled with the amount the invoice is above the flight log.">{(p) =>
          <input {...p} required inputMode="decimal" pattern="^\d+(\.\d{1,2})?$" value={v.amount} onChange={(e) => setV({ ...v, amount: e.target.value })} />}</Field>
        <Field label="Reason">{(p) => <textarea {...p} rows={3} maxLength={4000} value={v.reason} onChange={(e) => setV({ ...v, reason: e.target.value })} />}</Field>
        {err && <p className="field-error" role="alert">{err}</p>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy}>Open dispute</button></div>
      </form>
    </Dialog>);
}

/** Move a dispute on: raised, accepted, credited (with the credit note), rejected or withdrawn. */
export function UpdateDispute({ d, onClose, onDone }: { d: Dispute; onClose: () => void; onDone: () => void }) {
  const options = NEXT[d.status] ?? [];
  const [v, setV] = useState({ status: options[0] ?? d.status, agent_reply: d.agent_reply, credit_note_no: d.credit_note_no,
    credit_amount: d.credit_amount ?? d.amount, credit_date: d.credit_date ?? "", raised_on: d.raised_on ?? "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const credited = v.status === "CREDITED";
  return (
    <Dialog title={`${d.station.code} ${d.invoice_no}: ${d.line}`} onClose={onClose}>
      <p className="muted" style={{ marginTop: 0 }}>Disputed {d.currency} {money(d.amount)}. Now: <StatusChip s={d.status} /></p>
      <form onSubmit={async (e) => {
        e.preventDefault(); setBusy(true); setErr("");
        try {
          await api.put(`/disputes/${d.id}`, { status: v.status, agent_reply: v.agent_reply, raised_on: v.raised_on || null,
            ...(credited ? { credit_note_no: v.credit_note_no, credit_amount: v.credit_amount, credit_date: v.credit_date || null } : {}) });
          toast(`Dispute: ${STATUS_LABEL[v.status]}.`); onDone(); onClose();
        } catch (x) { setErr((x as ApiError).message); } finally { setBusy(false); }
      }}>
        <Field label="Move to">{(p) => <select {...p} value={v.status} onChange={(e) => setV({ ...v, status: e.target.value })}>
          {options.map((o) => <option key={o} value={o}>{STATUS_LABEL[o]}</option>)}</select>}</Field>
        {v.status === "RAISED" && <Field label="Raised with the agent on" hint="Today if empty.">{(p) =>
          <input {...p} type="date" value={v.raised_on} onChange={(e) => setV({ ...v, raised_on: e.target.value })} />}</Field>}
        <Field label="Agent's reply">{(p) => <textarea {...p} rows={2} maxLength={4000} value={v.agent_reply} onChange={(e) => setV({ ...v, agent_reply: e.target.value })} />}</Field>
        {credited && <div className="dp-credit">
          <Field label="Credit note number">{(p) => <input {...p} required maxLength={60} value={v.credit_note_no} onChange={(e) => setV({ ...v, credit_note_no: e.target.value })} />}</Field>
          <Field label={`Credited, ${d.currency}`}>{(p) => <input {...p} required inputMode="decimal" pattern="^\d+(\.\d{1,2})?$" value={v.credit_amount}
            onChange={(e) => setV({ ...v, credit_amount: e.target.value })} />}</Field>
          <Field label="Credit note date" hint="Today if empty.">{(p) => <input {...p} type="date" value={v.credit_date} onChange={(e) => setV({ ...v, credit_date: e.target.value })} />}</Field>
        </div>}
        {err && <p className="field-error" role="alert">{err}</p>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || options.length === 0}>Save</button></div>
      </form>
    </Dialog>);
}

/** A list of disputes with their state and the button to move each on. */
export function DisputeList({ rows, onChanged, showStation }: { rows: Dispute[]; onChanged: () => void; showStation?: boolean }) {
  const [editing, setEditing] = useState<Dispute | null>(null);
  if (rows.length === 0) return <p className="muted">No disputes.</p>;
  return (
    <>
      <div className="table-wrap">
        <table className="grid dp-table" aria-label="Disputes">
          <thead><tr>{showStation && <th>Station</th>}<th>Invoice</th><th>Line</th><th className="num">Disputed</th><th>Status</th>
            <th>Credit note</th><th className="num">Credited</th><th>Reason, reply</th><th /></tr></thead>
          <tbody>{rows.map((d) => (
            <tr key={d.id}>
              {showStation && <td><strong>{d.station.code}</strong><div className="muted">{d.kind_label}</div></td>}
              <td>{d.invoice_no}<div className="muted">opened {day(d.created_at)}<br />by {d.created_by}</div></td>
              <td>{d.line}</td>
              <td className="num">{d.currency} {money(d.amount)}</td>
              <td><StatusChip s={d.status} />{d.age_days !== null && <div className={d.age_days > 30 ? "dp-old" : "muted"}>{d.age_days} day(s){d.raised_on ? " since raised" : " open"}</div>}</td>
              <td>{d.credit_note_no}{d.credit_date && <div className="muted">{day(d.credit_date)}</div>}</td>
              <td className="num">{d.credit_amount ? `${d.currency} ${money(d.credit_amount)}` : ""}</td>
              <td className="dp-text">{d.reason}{d.agent_reply && <div className="muted">Agent: {d.agent_reply}</div>}</td>
              <td>{(NEXT[d.status] ?? []).length > 0 && <button className="btn" onClick={() => setEditing(d)}>Update</button>}</td>
            </tr>))}</tbody>
        </table>
      </div>
      {editing && <UpdateDispute d={editing} onClose={() => setEditing(null)} onDone={onChanged} />}
    </>);
}

export default function DisputesPage() {
  const [f, setF] = useState({ station_id: "", kind: "", status: "active", q: "", month_from: "", month_to: "" });
  const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v));
  const key = ["disputes", params];
  const qc = useQueryClient();
  const q = useQuery({ queryKey: key, queryFn: () => api.get<{ rows: Dispute[]; totals: Totals[]; stations: { id: string; code: string }[] }>(`/disputes${qs(params)}`) });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const set = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v });
  return (
    <>
      <div className="page-head">
        <div><h1>Disputes and credit notes</h1>
          <p className="muted" style={{ margin: 0 }}>Lines disputed with the agents, from <Link to="/verified-invoices">the uploaded invoices</Link>, until they are credited, rejected or withdrawn.</p></div>
        <div className="toolbar"><button className="btn" onClick={() => saveBlob(`/disputes/register.xlsx${qs(params)}`, "Invoice_disputes.xlsx")}>Export</button></div>
      </div>
      <div className="vi-filters" role="search">
        <label>Station<select value={f.station_id} onChange={(e) => set("station_id", e.target.value)}>
          <option value="">All stations</option>{(d?.stations ?? []).map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}</select></label>
        <label>Service<select value={f.kind} onChange={(e) => set("kind", e.target.value)}>
          <option value="">Both services</option><option value="AIRPORT">Airport</option><option value="GROUND_HANDLING">Ground handling</option></select></label>
        <label>Status<select value={f.status} onChange={(e) => set("status", e.target.value)}>
          <option value="active">Still open</option><option value="">All</option>
          {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Opened from<input type="month" value={f.month_from} onChange={(e) => set("month_from", e.target.value)} /></label>
        <label>to<input type="month" value={f.month_to} onChange={(e) => set("month_to", e.target.value)} /></label>
        <label className="vi-search">Search<input type="search" value={f.q} placeholder="Invoice, line, reason or credit note" onChange={(e) => set("q", e.target.value)} /></label>
      </div>
      {!d ? <Loading label="Loading the disputes" /> : <>
        <div className="dp-totals">{d.totals.length === 0 ? <span className="muted">Nothing disputed for these filters.</span> : d.totals.map((t) => (
          <div key={t.currency} className="dp-total"><strong>{t.currency}</strong>
            <span>Disputed <b>{money(t.disputed)}</b> ({t.count})</span><span>Still open <b>{money(t.open)}</b> ({t.open_count})</span>
            <span className="dp-rec">Recovered <b>{money(t.recovered)}</b></span></div>))}</div>
        <DisputeList rows={d.rows} showStation onChanged={() => qc.invalidateQueries({ queryKey: ["disputes"] })} />
      </>}
    </>);
}
