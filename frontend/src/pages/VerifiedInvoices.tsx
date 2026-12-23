import { useQuery } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { api, money, qs, saveBlob } from "../api";
import { ErrorState, Loading } from "../ui";

/* Verified invoices: every invoice uploaded to Invoice reconciliation, all stations, both services, all months, with
   who verified it and when, its remarks and its history from the audit trail. */

type Ev = { at: string; by: string; event: string; detail: string };
type Row = { id: string; station: { id: string; code: string; name: string }; kind: string; kind_label: string; agent: string;
  invoice_no: string; file_name: string; invoice_date: string; period_from: string; period_to: string; total: string | null;
  uploaded_by: string; uploaded_at: string; remarks: string; remarks_by: string; remarks_at: string | null;
  verified: boolean; verified_by: string; verified_at: string | null; history: Ev[] };
type Data = { rows: Row[]; counts: { shown: number; verified: number; not_verified: number; all_uploaded: number; all_verified: number };
  stations: { id: string; code: string }[]; verifiers: { id: string; name: string }[] };

const day = (iso: string) => iso ? new Date(iso.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "";
const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "";

export default function VerifiedInvoices() {
  const [f, setF] = useState({ station_id: "", kind: "", month_from: "", month_to: "", status: "verified", verified_by: "", q: "" });
  const [open, setOpen] = useState<string | null>(null);
  const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v));
  const q = useQuery({ queryKey: ["verified-invoices", params], queryFn: () => api.get<Data>(`/verified-invoices${qs(params)}`) });
  const set = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v });
  const d = q.data;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Verified invoices</h1>
          <p className="muted" style={{ margin: 0 }}>Every invoice checked in Invoice reconciliation, all stations, airport and ground handling, all months: who verified it, when, the remarks and its history.</p>
        </div>
        <div className="toolbar">
          <button className="btn" onClick={() => saveBlob(`/verified-invoices/register.xlsx${qs(params)}`, "Verified_invoices.xlsx")}>Export</button>
        </div>
      </div>
      <div className="vi-filters" role="search">
        <label>Station<select value={f.station_id} onChange={(e) => set("station_id", e.target.value)}>
          <option value="">All stations</option>{(d?.stations ?? []).map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}</select></label>
        <label>Service<select value={f.kind} onChange={(e) => set("kind", e.target.value)}>
          <option value="">Both services</option><option value="AIRPORT">Airport</option><option value="GROUND_HANDLING">Ground handling</option></select></label>
        <label>From month<input type="month" value={f.month_from} onChange={(e) => set("month_from", e.target.value)} /></label>
        <label>To month<input type="month" value={f.month_to} onChange={(e) => set("month_to", e.target.value)} /></label>
        <label>Status<select value={f.status} onChange={(e) => set("status", e.target.value)}>
          <option value="verified">Verified</option><option value="not_verified">Not verified yet</option><option value="all">All uploaded</option></select></label>
        <label>Verified by<select value={f.verified_by} onChange={(e) => set("verified_by", e.target.value)}>
          <option value="">Anyone</option>{(d?.verifiers ?? []).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
        <label className="vi-search">Search<input type="search" value={f.q} placeholder="Invoice no., file or remarks" onChange={(e) => set("q", e.target.value)} /></label>
        {Object.keys(params).some((k) => k !== "status") || f.status !== "verified"
          ? <button className="btn-link" onClick={() => setF({ station_id: "", kind: "", month_from: "", month_to: "", status: "verified", verified_by: "", q: "" })}>Clear filters</button> : null}
      </div>
      {!d ? <Loading label="Loading the verified invoices" /> : <>
        <p className="muted">{d.counts.shown} invoice(s) shown: {d.counts.verified} verified, {d.counts.not_verified} not verified yet.
          {" "}In all: {d.counts.all_verified} of {d.counts.all_uploaded} uploaded invoice(s) verified.</p>
        {d.rows.length === 0 ? <p className="muted">No invoices match these filters.</p> : (
          <div className="table-wrap">
            <table className="grid vi-table" aria-label="Verified invoices">
              <thead><tr><th>Station</th><th>Service</th><th>Invoice no.</th><th>Period</th><th className="num">Invoice total</th>
                <th>Status</th><th>Verified by</th><th>Remarks</th><th /></tr></thead>
              <tbody>{d.rows.map((r) => (
                <Fragment key={r.id}>
                  <tr>
                    <td><strong>{r.station.code}</strong></td>
                    <td>{r.kind_label}{r.agent && <div className="muted">{r.agent}</div>}</td>
                    <td>{r.invoice_no || r.file_name}{r.invoice_date && <div className="muted">dated {day(r.invoice_date)}</div>}</td>
                    <td>{day(r.period_from)} to {day(r.period_to)}</td>
                    <td className="num">{r.total ? money(r.total) : ""}</td>
                    <td>{r.verified ? <span className="vi-ok">✓ Verified</span> : <span className="vi-wait">Not verified</span>}</td>
                    <td>{r.verified ? <>{r.verified_by}<div className="muted">{when(r.verified_at)}</div></> : ""}</td>
                    <td className="vi-remarks">{r.remarks}{r.remarks && <div className="muted">{r.remarks_by}, {when(r.remarks_at)}</div>}</td>
                    <td><div className="vi-actions">
                      <button className="btn-link" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}>
                        {open === r.id ? "Hide history" : `History (${r.history.length})`}</button>
                      <Link to={`/station/summary?station=${r.station.id}&kind=${r.kind}&from=${r.period_from}&to=${r.period_to}`}>Open</Link>
                    </div></td>
                  </tr>
                  {open === r.id && (
                    <tr className="vi-history"><td colSpan={9}>
                      <ol>{r.history.map((e, i) => (
                        <li key={i}><span className="muted">{when(e.at)}</span> <strong>{e.event}</strong> by {e.by}{e.detail ? `: ${e.detail}` : ""}</li>))}
                        {r.history.length === 0 && <li className="muted">Uploaded by {r.uploaded_by}, {when(r.uploaded_at)}.</li>}</ol>
                    </td></tr>)}
                </Fragment>))}
              </tbody>
            </table>
          </div>)}
      </>}
    </>);
}
