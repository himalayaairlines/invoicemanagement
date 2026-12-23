import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, saveBlob } from "../api";
import { can, Dialog, ErrorState, Field, Loading, useMe, useToast } from "../ui";

/* Dhaka: the CAAB passenger reconciliation. One row per date: the flight log's figures (System), H9's DAC detail and
   CAAB's documents side by side, the tax CAAB billed against the tax expected at the agreement rates, and a status.
   System Non-SAARC = H9 Non-SAARC = transit = CAAB Area 1; System SAARC = H9 SAARC = non-transit = CAAB Area 2;
   System POB = H9 Total POB = CAAB Total Pax. The station reviews each date, enters remarks and verifies it. */

type Pax = { pob: number; non_saarc: number; saarc: number };
type RecStatus = "Matched" | "Discrepancy" | "Pending" | "Missing Record";
type Who = { by: string; at: string };
export type RecRow = {
  date: string; flight: string; flight_log_ids: string[];
  system: (Pax & { infant: number; flight_log: Pax; changed: string[] }) | null;
  h9: Pax | null;
  caab: { total: number; area1: number | null; area2: number | null; source: string } | null;
  billed: Record<string, string> | null; expected: Record<string, string> | null; variance: Record<string, string> | null;
  pax_variance: { total: number; non_saarc: number | null; saarc: number | null; against: string } | null;
  status: RecStatus; missing: string[]; differences: string[]; bad: string[];
  pax_status: RecStatus; tax_status: RecStatus; tax_differences: string[];
  by_tax: Record<string, { billed: string; expected: string | null; variance: string | null; currency: string; typed: boolean; parts?: Record<string, string> }>;
  checks: { h9: "completed" | "pending"; caab: "completed" | "partly" | "pending"; caab_docs: string[]; caab_pending: string[] };
  remarks: string; verified: Who | null; verified_before: Who | null;
  typed: { h9: boolean; caab: boolean; billed: string[] };
  manual: Record<ManualKey, number | string | null>;
};
type ManualKey = "h9_pob" | "h9_non_saarc" | "caab_total" | "caab_area1" | "caab_area2" | "billed_ow" | "billed_fatt" | "billed_bd" | "billed_p7p8";
const MANUAL_KEYS: ManualKey[] = ["h9_pob", "h9_non_saarc", "caab_total", "caab_area1", "caab_area2", "billed_ow", "billed_fatt", "billed_bd", "billed_p7p8"];
const BILLED: { key: ManualKey; doc: string; label: string }[] = [
  { key: "billed_ow", doc: "OW sheet", label: "OW tax billed (BDT)" }, { key: "billed_fatt", doc: "FATT sheet", label: "FATT billed (BDT)" },
  { key: "billed_bd", doc: "EMB bill (BD)", label: "Embarkation fee BD billed (BDT)" }, { key: "billed_p7p8", doc: "ADS bill (P7/P8)", label: "P7 + P8 billed (US$)" }];
type TaxLine = { tax: string; currency: string; document: string; pending: boolean; no_rate?: boolean; billed: string | null; expected: string | null; variance: string | null };
export type RecData = {
  month: string; station: string; rows: RecRow[];
  summary: { pax: Record<string, number | null>; taxes: TaxLine[]; totals: Record<string, { billed: string; expected: string; variance: string }> };
  sources: { h9: { imported: boolean; file_name: string }; caab: { kind: string; name: string; file_name: string; invoice_no: string }[];
    caab_pending: string[]; flight_log_days: number };
  counts: Record<RecStatus, number>; verified: number;
};

const TONE: Record<RecStatus, string> = { Matched: "status-good", Discrepancy: "status-bad", Pending: "status-neutral", "Missing Record": "status-warn" };
const STATUSES: RecStatus[] = ["Matched", "Discrepancy", "Pending", "Missing Record"];
const num = (n: number | null | undefined) => n === null || n === undefined ? "–" : n.toLocaleString("en-US");
const amt = (v: string | null | undefined) => v === null || v === undefined ? "–"
  : Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const signed = (v: string | null | undefined) => v === null || v === undefined ? "–" : Number(v) > 0 ? `+${amt(v)}` : amt(v);
const dayLabel = (d: string) => new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
const stamp = (iso: string) => new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

const TAX_ORDER = ["OW", "FATT", "EMB", "P7P8"];
const TAX_LABEL: Record<string, string> = { OW: "OW travel tax", FATT: "FATT", EMB: "Embarkation fee BD", P7P8: "P7 + P8" };
export type Mode = "pax" | "tax";
// The passenger reconciliation shows no amounts; the tax reconciliation shows the passengers the tax is worked on and the tax.
const statusOf = (r: RecRow, mode: Mode) => mode === "pax" ? r.pax_status : r.tax_status;
const reasonsOf = (r: RecRow, mode: Mode) => mode === "pax"
  ? [...r.missing, ...r.differences.filter((x) => !r.tax_differences.includes(x))] : r.tax_differences;

export default function CaabReconciliation({ stationId, month, version, mode = "pax" }: { stationId: string; month: string; version: number; mode?: Mode }) {
  const me = useMe();
  const toast = useToast();
  const qc = useQueryClient();
  const base = `/stations/${stationId}/transit-check/${month}/caab-reconciliation`;
  const key = ["caab-rec", stationId, month, version];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<RecData>(base), placeholderData: (prev) => prev });
  const canEdit = can(me, "caab_rec.edit");
  const [only, setOnly] = useState<RecStatus | "">("");
  const [open, setOpen] = useState<RecRow | null>(null);
  const [adding, setAdding] = useState(false);
  const [why, setWhy] = useState<Set<string>>(new Set());
  const [allWhy, setAllWhy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return <Loading label="Reconciling" />;
  const d = q.data;
  const rows = d.rows.filter((r) => !only || statusOf(r, mode) === only);
  const counts = Object.fromEntries(STATUSES.map((s) => [s, d.rows.filter((r) => statusOf(r, mode) === s).length])) as Record<RecStatus, number>;
  const taxes = TAX_ORDER.filter((k) => d.rows.some((r) => r.by_tax?.[k]));
  const took = (data: RecData) => { qc.setQueryData(key, data); qc.invalidateQueries({ queryKey: ["transit-check", stationId, month, "trail"] }); };
  const verifyMatched = async () => {
    setBusy(true); setError("");
    try {
      const before = d.verified;
      const data = await api.post<RecData>(`${base}/verify-matched`, {});
      took(data);
      toast(`${data.verified - before} matched date(s) verified.`);
    } catch (e) { setError((e as ApiError).message); } finally { setBusy(false); }
  };
  const toVerify = d.rows.filter((r) => r.status === "Matched" && !r.verified).length;
  const p = d.summary.pax;
  const bad = (r: RecRow, k: string) => r.bad.includes(k) ? " cr-off" : "";

  return (
    <section className="panel" aria-labelledby="cr-title">
      <div className="dv-head">
        <div>
          <h2 id="cr-title" style={{ fontSize: 17, margin: 0 }}>{mode === "pax" ? "CAAB reconciliation: passengers" : "Tax reconciliation: passengers and tax by date"}</h2>
          <p className="muted" style={{ margin: "2px 0 0" }}>
            Flight log: {d.sources.flight_log_days} date(s).{" "}
            H9 DAC detail: {d.sources.h9.imported ? <span className="cr-done">completed</span> : <span className="cr-pending">pending (not imported)</span>}.{" "}
            CAAB: {d.sources.caab.length ? <span className="cr-done">{d.sources.caab.map((x) => x.name).join(", ")}</span> : null}
            {d.sources.caab_pending.length ? <>{d.sources.caab.length ? "; " : ""}<span className="cr-pending">pending {d.sources.caab_pending.join(", ")}</span></> : null}.
          </p>
        </div>
        <div className="toolbar">
          {canEdit && <button className="btn" onClick={() => setAdding(true)}>Enter a date by hand</button>}
          {canEdit && <button className="btn" disabled={busy || toVerify === 0} onClick={verifyMatched}>Verify all matched ({toVerify})</button>}
          <button className="btn btn-primary" onClick={() => saveBlob(`${base}.xlsx`, `${d.station}_CAAB_passenger_reconciliation_${month}.xlsx`)}>Export to Excel</button>
        </div>
      </div>
      {error && <div className="notice notice-bad" role="alert" style={{ margin: "10px 16px 0" }}>{error}</div>}
      <div className="cr-filters" role="group" aria-label="Show">
        <button aria-pressed={only === ""} onClick={() => setOnly("")}>All {d.rows.length}</button>
        {STATUSES.map((s) => (
          <button key={s} aria-pressed={only === s} onClick={() => setOnly(only === s ? "" : s)}>
            <span className={`status ${TONE[s]}`}><span className="status-mark" aria-hidden="true" />{s}</span> {counts[s]}</button>))}
        <label className="dv-all" style={{ marginLeft: "auto" }}><input type="checkbox" checked={allWhy} onChange={(e) => setAllWhy(e.target.checked)} /> Show every reason</label>
        <span className="muted" style={{ marginLeft: 12 }}>Verified {d.verified} of {d.rows.length}</span>
      </div>

      {d.rows.length === 0 ? <p className="muted" style={{ margin: "0 16px 16px" }}>No DAC-KTM departure in the flight log, and nothing imported, for this month.</p>
        : mode === "tax" ? <TaxTable rows={rows} taxes={taxes} canEdit={canEdit} allWhy={allWhy} why={why} setWhy={setWhy} onOpen={setOpen} /> : (
        <div style={{ overflowX: "auto" }}>
          <table className="table cr-table" aria-label="CAAB passenger reconciliation">
            <thead>
              <tr>
                <th rowSpan={2}>Date</th><th rowSpan={2}>Flight</th>
                <th rowSpan={2} className="num cr-sys">System POB</th><th rowSpan={2} className="num cr-sys">System Non-SAARC</th><th rowSpan={2} className="num cr-sys">System SAARC</th>
                <th rowSpan={2} className="num cr-h9">H9 Non-SAARC</th><th rowSpan={2} className="num cr-h9">H9 SAARC</th><th rowSpan={2} className="num cr-h9">H9 Total POB</th>
                <th rowSpan={2} className="num cr-caab">CAAB Area 1</th><th rowSpan={2} className="num cr-caab">CAAB Area 2</th><th rowSpan={2} className="num cr-caab">CAAB Total Pax</th>
                <th colSpan={3} className="cr-var cr-group">Pax Variance (CAAB − System)</th><th rowSpan={2}>Status</th><th rowSpan={2}>Remarks</th>
              </tr>
              <tr><th className="num cr-var">Total</th><th className="num cr-var">Non-SAARC</th><th className="num cr-var">SAARC</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <Fragment key={r.date}>
                  <tr className={r.pax_status === "Matched" ? "" : "cr-flagged"} data-testid="cr-row">
                    <td style={{ whiteSpace: "nowrap" }}>{dayLabel(r.date)}</td>
                    <td>{r.flight || "–"}</td>
                    {(["pob", "non_saarc", "saarc"] as const).map((k) => (
                      <td key={k} className={`num cr-sys${bad(r, `sys_${k}`)}`}>
                        {num(r.system?.[k])}
                        {r.system?.changed.includes(k) && <span className="cr-changed" title={`Flight log: ${r.system.flight_log[k]}`}>changed (log {r.system.flight_log[k]})</span>}
                      </td>))}
                    <td className={`num cr-h9${bad(r, "h9_non_saarc")}`}>{num(r.h9?.non_saarc)}</td>
                    <td className={`num cr-h9${bad(r, "h9_saarc")}`}>{num(r.h9?.saarc)}</td>
                    <td className={`num cr-h9${bad(r, "h9_pob")}`}>{num(r.h9?.pob)}{r.typed.h9 && <span className="cr-changed">by hand</span>}</td>
                    <td className={`num cr-caab${bad(r, "caab_area1")}`}>{num(r.caab?.area1)}</td>
                    <td className={`num cr-caab${bad(r, "caab_area2")}`}>{num(r.caab?.area2)}</td>
                    <td className={`num cr-caab${bad(r, "caab_total")}`}>{num(r.caab?.total)}{r.typed.caab && <span className="cr-changed">by hand</span>}</td>
                    {(["total", "non_saarc", "saarc"] as const).map((k) => {
                      const v = r.pax_variance?.[k];
                      return <td key={k} className={`num cr-var${v ? " cr-off" : ""}`}
                        title={r.pax_variance && r.pax_variance.against !== "system" ? `CAAB less ${r.pax_variance.against} (not in the flight log)` : undefined}>
                        {v === null || v === undefined ? <span className="muted">{r.caab ? "–" : "Pending"}</span> : v > 0 ? `+${v}` : v}</td>;
                    })}
                    <td>
                      <span className={`status ${TONE[r.pax_status]}`}><span className="status-mark" aria-hidden="true" />{r.pax_status}</span>
                      <div className="cr-checks">H9 {r.checks.h9}, CAAB {r.checks.caab}</div>
                      {reasonsOf(r, "pax").length > 0 && !allWhy && (
                        <button className="btn-link cr-whybtn" aria-expanded={why.has(r.date)}
                          onClick={() => setWhy((w) => { const n = new Set(w); if (n.has(r.date)) n.delete(r.date); else n.add(r.date); return n; })}>
                          {why.has(r.date) ? "Hide reasons" : `Why (${reasonsOf(r, "pax").length})`}</button>)}
                      {r.verified ? <div className="cr-verified">Verified by {r.verified.by}</div>
                        : r.verified_before ? <div className="cr-pending">Changed since verified</div> : null}
                    </td>
                    <td className="cr-remarks">
                      {r.remarks && <div className="wrap">{r.remarks}</div>}
                      <button className="btn-link" onClick={() => setOpen(r)}>{canEdit ? (r.verified ? "Review" : "Review and verify") : "Details"}</button>
                    </td>
                  </tr>
                  {reasonsOf(r, "pax").length > 0 && (allWhy || why.has(r.date)) && (
                    <tr className="cr-why"><td />
                      <td colSpan={15}><ul>{reasonsOf(r, "pax").map((x) => <li key={x}>{x}</li>)}</ul></td></tr>)}
                </Fragment>))}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={2}>Monthly total</th>
                <th className="num">{num(p.sys_pob)}</th><th className="num">{num(p.sys_non_saarc)}</th><th className="num">{num(p.sys_saarc)}</th>
                <th className="num">{num(p.h9_non_saarc)}</th><th className="num">{num(p.h9_saarc)}</th><th className="num">{num(p.h9_pob)}</th>
                <th className="num">{num(p.caab_area1)}</th><th className="num">{num(p.caab_area2)}</th><th className="num">{num(p.caab_total)}</th>
                {(["var_total", "var_non_saarc", "var_saarc"] as const).map((k) => {
                  const v = p[k];
                  return <th key={k} className={`num${v ? " tc-bad" : ""}`}>{v === null || v === undefined ? "–" : v > 0 ? `+${v}` : v}</th>;
                })}
                <th colSpan={2} />
              </tr>
            </tfoot>
          </table>
        </div>)}

      {mode === "pax" ? <p className="muted" style={{ margin: "8px 16px 16px", fontSize: 13 }}>
        Passengers only: the tax amounts are in Tax reconciliation. A cell in red differs from the system's figure, and Pax Variance is
        CAAB's passengers less the system's (less H9's where the date is not in the flight log).</p> : <>
      <h3 className="cr-sub">Monthly summary: billed, expected and variance by tax</h3>
      <div style={{ overflowX: "auto" }}>
        <table className="table cr-summary" aria-label="Monthly summary by tax">
          <thead><tr><th>Tax</th><th>CAAB document</th><th>Currency</th><th className="num">Billed tax</th><th className="num">Expected tax</th><th className="num">Amount variance</th></tr></thead>
          <tbody>{d.summary.taxes.map((t) => (
            <tr key={t.tax}>
              <td>{t.tax}</td><td>{t.document}</td><td>{t.currency}</td>
              {t.pending ? <td colSpan={3} className="num muted">Pending: not imported</td> : t.no_rate ? <>
                <td className="num">{amt(t.billed)}</td><td colSpan={2} className="num tc-bad">No agreement rate in Rates and costs: not compared</td></> : <>
                <td className="num">{amt(t.billed)}</td><td className="num">{amt(t.expected)}</td>
                <td className={`num ${Math.abs(Number(t.variance)) >= 0.01 ? "tc-bad" : ""}`}>{signed(t.variance)}</td></>}
            </tr>))}</tbody>
          <tfoot>{Object.entries(d.summary.totals).map(([cur, t]) => (
            <tr key={cur}><th colSpan={2}>Total {cur} compared (with VAT)</th><th>{cur}</th><th className="num">{amt(t.billed)}</th>
              <th className="num">{amt(t.expected)}</th><th className={`num ${Math.abs(Number(t.variance)) >= 0.01 ? "tc-bad" : ""}`}>{signed(t.variance)}</th></tr>))}</tfoot>
        </table>
      </div>
      <p className="muted" style={{ margin: "8px 16px 16px", fontSize: 13 }}>
        Expected tax is worked out at the agreement rates on the system's passengers: OW and FATT on Non-SAARC (Area 1) and SAARC (Area 2),
        the embarkation fee on every passenger, P7/P8 on SAARC passengers and infants and on Non-SAARC passengers. CAAB charges the VAT on each
        bill's month total, so the VAT is compared here only. The passengers by date are the system's (H9's where the date is not in the flight log).</p></>}

      {adding && <AddDate month={month} rows={d.rows} onClose={() => setAdding(false)}
        onPick={(day) => {
          setAdding(false);
          const known = d.rows.find((r) => r.date === day);
          setOpen(known ?? { date: day, flight: "", flight_log_ids: [], system: null, h9: null, caab: null, billed: null, expected: null, variance: null, pax_variance: null,
            status: "Pending", pax_status: "Pending", tax_status: "Pending", tax_differences: [], by_tax: {}, missing: [], differences: [], bad: [], remarks: "", verified: null, verified_before: null,
            checks: { h9: d.sources.h9.imported ? "completed" : "pending", caab: "pending", caab_docs: d.sources.caab.map((x) => x.name), caab_pending: d.sources.caab_pending },
            typed: { h9: false, caab: false, billed: [] }, manual: Object.fromEntries(MANUAL_KEYS.map((k) => [k, null])) as RecRow["manual"] });
        }} />}
      {open && <ReviewRow mode={mode} row={open} base={base} canEdit={canEdit} stationId={stationId} onClose={() => setOpen(null)}
        onSaved={(data, msg) => { took(data); setOpen(null); toast(msg); }} />}
    </section>
  );
}

function ReviewRow({ mode, row, base, canEdit, stationId, onClose, onSaved }: { mode: Mode; row: RecRow; base: string; canEdit: boolean; stationId: string;
  onClose: () => void; onSaved: (d: RecData, msg: string) => void }) {
  const s = row.system;
  const [fig, setFig] = useState({ pob: String(s?.pob ?? ""), non_saarc: String(s?.non_saarc ?? ""), saarc: String(s?.saarc ?? "") });
  const [remarks, setRemarks] = useState(row.remarks);
  const [verify, setVerify] = useState(!!row.verified);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const figChanged = !!s && (["pob", "non_saarc", "saarc"] as const).some((k) => fig[k] !== String(s[k]));
  const [hand, setHand] = useState<Record<ManualKey, string>>(() =>
    Object.fromEntries(MANUAL_KEYS.map((k) => [k, row.manual[k] === null || row.manual[k] === undefined ? "" : String(row.manual[k])])) as Record<ManualKey, string>);
  const handChanged = MANUAL_KEYS.some((k) => hand[k] !== (row.manual[k] === null || row.manual[k] === undefined ? "" : String(row.manual[k])));
  // Typed by hand only where nothing is imported for the date.
  const h9Open = !row.h9 || row.typed.h9;
  const caabOpen = !row.caab || row.typed.caab;
  const billedOpen = (doc: string) => !row.checks.caab_docs.includes(doc);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    const body: Record<string, unknown> = { remarks };
    if (handChanged) {
      const out: Record<string, number | string | null> = {};
      for (const k of MANUAL_KEYS) {
        const v = hand[k].trim().replace(/,/g, "");
        if (!v) { out[k] = null; continue; }
        if (k.startsWith("billed")) {
          if (!/^\d+(\.\d{1,2})?$/.test(v)) { setError("Billed tax must be an amount, e.g. 158000.00."); return; }
          out[k] = v;
        } else {
          if (!/^\d{1,4}$/.test(v) || Number(v) > 1000) { setError("Passenger figures must be whole numbers from 0 to 1000."); return; }
          out[k] = Number(v);
        }
      }
      body.manual = out;
    }
    if (figChanged) {
      const out: Record<string, number> = {};
      for (const k of ["pob", "non_saarc", "saarc"] as const) {
        if (!/^\d{1,4}$/.test(fig[k].trim()) || Number(fig[k]) > 1000) { setError("Passenger figures must be whole numbers from 0 to 1000."); return; }
        out[k] = Number(fig[k]);
      }
      if (out.pob !== out.non_saarc + out.saarc) { setError(`System POB ${out.pob} must be Non-SAARC ${out.non_saarc} + SAARC ${out.saarc}.`); return; }
      body.system = out;
    }
    if (verify !== !!row.verified || (verify && figChanged)) body.verify = verify;
    if (verify && !row.verified && row.status !== "Matched" && !remarks.trim() && !figChanged && !handChanged) {
      setError(`This date is ${row.status}: enter a remark saying why it is verified.`); return;
    }
    setBusy(true);
    try { onSaved(await api.put<RecData>(`${base}/${row.date}`, body), `${dayLabel(row.date)} saved.`); }
    catch (err) { setError((err as ApiError).message); setBusy(false); }
  };
  const reset = async () => {
    setBusy(true); setError("");
    try { onSaved(await api.put<RecData>(`${base}/${row.date}`, { reset_system: true }), "Back to the flight log's figures."); }
    catch (err) { setError((err as ApiError).message); setBusy(false); }
  };

  return (
    <Dialog title={`${dayLabel(row.date)}${row.flight ? `, ${row.flight}` : ""}: ${mode === "pax" ? "passengers" : "tax"} ${statusOf(row, mode)}`} onClose={onClose} wide>
      {reasonsOf(row, mode).length > 0
        ? <ul className="cr-dlg-list">{reasonsOf(row, mode).map((x) => <li key={x}>{x}</li>)}</ul>
        : <p style={{ marginTop: 0 }}>{statusOf(row, mode) === "Matched" ? (mode === "pax" ? "Every passenger figure matches." : "The tax billed matches the tax expected.") : "No difference found so far."}</p>}
      {mode === "pax" && row.tax_status === "Discrepancy" && <p className="muted">The tax for this date differs too: see Tax reconciliation.</p>}
      {mode === "tax" && row.pax_status !== "Matched" && <p className="muted">The passengers for this date are {row.pax_status}: see CAAB reconciliation.</p>}
      {row.status === "Pending" && <p className="muted">Pending: {[row.checks.h9 === "pending" ? "H9 DAC detail" : "", ...row.checks.caab_pending].filter(Boolean).join(", ")} not imported yet.</p>}
      {row.verified_before && !row.verified && <p className="cr-pending">Verified by {row.verified_before.by} on {stamp(row.verified_before.at)}, but the figures have changed since: verify it again.</p>}
      {row.verified && <p className="cr-verified">Verified by {row.verified.by} on {stamp(row.verified.at)}.</p>}
      <form onSubmit={save} noValidate>
        {mode === "pax" && <fieldset className="cr-fig" disabled={!canEdit || !s}>
          <legend>System figures {s ? "(from the daily flight log)" : ""}</legend>
          {!s ? <p className="muted" style={{ margin: 0 }}>No DAC-KTM departure is entered in the flight log for this date.
            {" "}<Link to={`/station/flight-log?station=${stationId}&date=${row.date}`}>Open the daily flight log</Link> to enter it.</p> : <>
            <div className="cr-fig-row">
              {(["pob", "non_saarc", "saarc"] as const).map((k) => (
                <Field key={k} label={{ pob: "System POB", non_saarc: "System Non-SAARC (transit)", saarc: "System SAARC (non-transit)" }[k]}
                  hint={`Flight log: ${s.flight_log[k]}`}>
                  {(p) => <input {...p} inputMode="numeric" value={fig[k]}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFig((f) => {
                        const n = { ...f, [k]: v };
                        // POB = Non-SAARC + SAARC: changing POB or Non-SAARC works out SAARC.
                        if (k !== "saarc" && /^\d+$/.test(n.pob) && /^\d+$/.test(n.non_saarc)) n.saarc = String(Number(n.pob) - Number(n.non_saarc));
                        return n;
                      });
                    }} />}
                </Field>))}
            </div>
            <p className="muted" style={{ margin: "0 0 4px", fontSize: 13 }}>A change here is for the reconciliation only: the flight log itself is not changed. It is kept in the audit trail.
              {s.changed.length > 0 && canEdit && <> <button type="button" className="btn-link" disabled={busy} onClick={reset}>Back to the flight log's figures</button></>}</p>
          </>}
        </fieldset>}
        {mode === "pax" && <fieldset className="cr-fig" disabled={!canEdit}>
          <legend>H9 and CAAB figures entered by hand</legend>
          <p className="muted" style={{ margin: "0 0 6px", fontSize: 13 }}>For a date whose H9 DAC detail or CAAB document is not imported: type the figures from the paper.
            An imported document takes their place.</p>
          <div className="cr-fig-row">
            {([["h9_pob", "H9 Total POB", h9Open], ["h9_non_saarc", "H9 Non-SAARC (transit)", h9Open]] as [ManualKey, string, boolean][]).map(([k, label, on]) => (
              <Field key={k} label={label} hint={on ? (k === "h9_non_saarc" && /^\d+$/.test(hand.h9_pob) && /^\d+$/.test(hand.h9_non_saarc)
                ? `H9 SAARC: ${Number(hand.h9_pob) - Number(hand.h9_non_saarc)}` : undefined) : "From the H9 DAC detail"}>
                {(p) => <input {...p} inputMode="numeric" disabled={!on} value={on ? hand[k] : String(k === "h9_pob" ? row.h9?.pob ?? "" : row.h9?.non_saarc ?? "")}
                  onChange={(e) => setHand((h) => ({ ...h, [k]: e.target.value }))} />}
              </Field>))}
            <div />
            {([["caab_area1", "CAAB Area 1 (Non-SAARC)"], ["caab_area2", "CAAB Area 2 (SAARC)"], ["caab_total", "CAAB Total Pax"]] as [ManualKey, string][]).map(([k, label]) => (
              <Field key={k} label={label} hint={caabOpen ? undefined : `From the ${row.caab?.source ?? "CAAB document"}`}>
                {(p) => <input {...p} inputMode="numeric" disabled={!caabOpen}
                  value={caabOpen ? hand[k] : String({ caab_total: row.caab?.total, caab_area1: row.caab?.area1, caab_area2: row.caab?.area2 }[k as "caab_total"] ?? "")}
                  onChange={(e) => setHand((h) => ({ ...h, [k]: e.target.value }))} />}
              </Field>))}
          </div>
        </fieldset>}
        {mode === "tax" && <fieldset className="cr-fig" disabled={!canEdit}>
          <legend>Tax billed, entered by hand</legend>
          <p className="muted" style={{ margin: "0 0 6px", fontSize: 13 }}>For a CAAB document that is not imported: type the amount billed for this date. An imported document takes its place.</p>
          <div className="cr-fig-row">
            {BILLED.map((b) => (
              <Field key={b.key} label={b.label} hint={billedOpen(b.doc) ? undefined : `From the ${b.doc}`}>
                {(p) => <input {...p} inputMode="decimal" disabled={!billedOpen(b.doc)} value={billedOpen(b.doc) ? hand[b.key] : ""}
                  placeholder={billedOpen(b.doc) ? "" : "imported"} onChange={(e) => setHand((h) => ({ ...h, [b.key]: e.target.value }))} />}
              </Field>))}
          </div>
        </fieldset>}
        <Field label="Remarks" hint="Required to verify a date that is not Matched: what was found and what was done (e.g. raised with CAAB).">
          {(p) => <textarea {...p} rows={3} maxLength={500} value={remarks} disabled={!canEdit} onChange={(e) => setRemarks(e.target.value)} />}
        </Field>
        {canEdit && <label className="cr-verify"><input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} /> Verified: I have reviewed this date</label>}
        {error && <div className="notice notice-bad" role="alert">{error}</div>}
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>{canEdit ? "Cancel" : "Close"}</button>
          {canEdit && <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>}
        </div>
      </form>
    </Dialog>
  );
}

function TaxTable({ rows, taxes, canEdit, allWhy, why, setWhy, onOpen }: { rows: RecRow[]; taxes: string[]; canEdit: boolean; allWhy: boolean;
  why: Set<string>; setWhy: (f: (w: Set<string>) => Set<string>) => void; onOpen: (r: RecRow) => void }) {
  const pax = (r: RecRow) => r.system ?? (r.h9 ? { ...r.h9, infant: 0 } : null);
  const cur = (k: string) => rows.map((r) => r.by_tax?.[k]?.currency).find(Boolean) ?? "";
  const total = (k: string, f: "billed" | "expected" | "variance") => rows.reduce((t, r) => t + Number(r.by_tax?.[k]?.[f] ?? 0), 0).toFixed(2);
  const paxTotal = (f: "non_saarc" | "saarc" | "pob" | "infant") => rows.reduce((t, r) => t + Number((pax(r) as Record<string, number> | null)?.[f] ?? 0), 0);
  const cols = 6 + taxes.length * 3 + 2;
  return (
    <div style={{ overflowX: "auto" }}>
      <table className="table cr-table" aria-label="Tax reconciliation by date">
        <thead>
          <tr>
            <th rowSpan={2}>Date</th><th rowSpan={2}>Flight</th>
            <th colSpan={4} className="cr-sys cr-group">Passengers taxed</th>
            {taxes.map((k) => <th key={k} colSpan={3} className="cr-caab cr-group">{TAX_LABEL[k]} ({cur(k)})</th>)}
            <th rowSpan={2}>Status</th><th rowSpan={2}>Remarks</th>
          </tr>
          <tr>
            <th className="num cr-sys">Non-SAARC</th><th className="num cr-sys">SAARC</th><th className="num cr-sys">Infant</th><th className="num cr-sys">POB</th>
            {taxes.map((k) => <Fragment key={k}><th className="num">Billed</th><th className="num">Expected</th><th className="num cr-var">Variance</th></Fragment>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const p = pax(r);
            const reasons = reasonsOf(r, "tax");
            return (
              <Fragment key={r.date}>
                <tr className={r.tax_status === "Matched" ? "" : "cr-flagged"} data-testid="cr-tax-row">
                  <td style={{ whiteSpace: "nowrap" }}>{dayLabel(r.date)}</td><td>{r.flight || "–"}</td>
                  <td className="num cr-sys">{num(p?.non_saarc)}</td><td className="num cr-sys">{num(p?.saarc)}</td>
                  <td className="num cr-sys">{num(p ? p.infant : null)}</td>
                  <td className="num cr-sys">{num(p?.pob)}{!r.system && r.h9 && <span className="cr-changed">H9</span>}</td>
                  {taxes.map((k) => {
                    const t = r.by_tax?.[k];
                    if (!t) return <td key={k} colSpan={3} className="num muted">Pending</td>;
                    const off = t.variance !== null && Math.abs(Number(t.variance)) >= 0.01;
                    return (
                      <Fragment key={k}>
                        <td className="num">{amt(t.billed)}{t.typed && <span className="cr-changed">by hand</span>}</td>
                        <td className="num">{t.expected === null ? <span className="tc-bad">no rate</span> : amt(t.expected)}
                          {t.parts && <span className="cr-changed">{Object.entries(t.parts).map(([x, v]) => `${x} ${amt(v)}`).join(", ")}</span>}</td>
                        <td className={`num cr-var${off ? " cr-off" : ""}`}>{signed(t.variance)}</td>
                      </Fragment>);
                  })}
                  <td>
                    <span className={`status ${TONE[r.tax_status]}`}><span className="status-mark" aria-hidden="true" />{r.tax_status}</span>
                    {reasons.length > 0 && !allWhy && (
                      <button className="btn-link cr-whybtn" aria-expanded={why.has(r.date)}
                        onClick={() => setWhy((w) => { const n = new Set(w); if (n.has(r.date)) n.delete(r.date); else n.add(r.date); return n; })}>
                        {why.has(r.date) ? "Hide reasons" : `Why (${reasons.length})`}</button>)}
                    {r.verified ? <div className="cr-verified">Verified by {r.verified.by}</div>
                      : r.verified_before ? <div className="cr-pending">Changed since verified</div> : null}
                  </td>
                  <td className="cr-remarks">
                    {r.remarks && <div className="wrap">{r.remarks}</div>}
                    <button className="btn-link" onClick={() => onOpen(r)}>{canEdit ? (r.verified ? "Review" : "Review and verify") : "Details"}</button>
                  </td>
                </tr>
                {reasons.length > 0 && (allWhy || why.has(r.date)) && (
                  <tr className="cr-why"><td /><td colSpan={cols - 1}><ul>{reasons.map((x) => <li key={x}>{x}</li>)}</ul></td></tr>)}
              </Fragment>);
          })}
        </tbody>
        <tfoot>
          <tr>
            <th colSpan={2}>Monthly total</th>
            <th className="num">{num(paxTotal("non_saarc"))}</th><th className="num">{num(paxTotal("saarc"))}</th>
            <th className="num">{num(paxTotal("infant"))}</th><th className="num">{num(paxTotal("pob"))}</th>
            {taxes.map((k) => {
              const v = total(k, "variance");
              return <Fragment key={k}><th className="num">{amt(total(k, "billed"))}</th><th className="num">{amt(total(k, "expected"))}</th>
                <th className={`num${Math.abs(Number(v)) >= 0.01 ? " tc-bad" : ""}`}>{signed(v)}</th></Fragment>;
            })}
            <th colSpan={2} />
          </tr>
        </tfoot>
      </table>
    </div>);
}

function AddDate({ month, rows, onClose, onPick }: { month: string; rows: RecRow[]; onClose: () => void; onPick: (day: string) => void }) {
  const [day, setDay] = useState(`${month}-01`);
  const last = new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5, 7)), 0)).getUTCDate();
  const known = rows.some((r) => r.date === day);
  return (
    <Dialog title="Enter a date by hand" onClose={onClose}>
      <p style={{ marginTop: 0 }}>Pick the flight date, then type its H9 and CAAB figures from the papers.</p>
      <Field label="Date" hint={known ? "This date is already in the table: it opens there." : undefined}>
        {(p) => <input {...p} type="date" min={`${month}-01`} max={`${month}-${String(last).padStart(2, "0")}`} value={day}
          onChange={(e) => setDay(e.target.value)} />}
      </Field>
      <div className="actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-primary" disabled={!day.startsWith(month)} onClick={() => onPick(day)}>Continue</button>
      </div>
    </Dialog>);
}
