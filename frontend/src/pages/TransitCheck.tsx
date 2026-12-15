import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, money, saveBlob } from "../api";
import { can, Dialog, ErrorState, Field, Loading, useMe, useToast } from "../ui";

/* Dhaka tax verification. H9's monthly transit report and POB report, and CAAB's monthly tax invoice, imported here.
   Each DAC-KTM departure is checked against the reports (POB, connecting, point-to-point/SAARC), the expected CAAB tax is
   worked out at the agreement rates, and the invoice is reconciled against it. Every discrepancy keeps a status and a note,
   and every change is in the audit trail. */

type Side = { pob: number | null; transit: number | null; p2p: number | null; sectors: Record<string, number> | null;
  infant?: number; saarc?: number | null; saarc_typed?: boolean };
type FlightCheck = { flight_log_id: string; date: string; flight: string; status: string; entered: Side; report: Side; errors: number };
type Status = "OPEN" | "INVESTIGATING" | "RESOLVED" | "ACCEPTED" | "DELETED";
type Issue = {
  key: string; kind: string; level: "error" | "check"; date: string; flight: string; message: string; flight_log_id: string | null;
  expected: number | null; entered: number | null; variance: number | null; source: "reports" | "invoice";
  amount_variance?: string; currency?: string;
  status: Status; note: string; updated_by: string | null; updated_at: string | null;
};
type ImportInfo = { file_name: string; uploaded_at: string; rows: number; warnings: string[] };
type Line = { code: string; label: string; basis: string; currency: string; rates: string[]; expected_pax: number; logged_pax: number;
  expected_amount: string; invoiced_pax: number | null; invoiced_amount: string | null; pax_variance?: number; amount_variance?: string };
type Reconciliation = {
  lines: Line[]; unmatched: { text: string; pax: number; amount: string; currency: string }[];
  flights: { date: string; flight: string; code: string; expected_pax: number; invoiced_pax: number; variance: number; in_system: boolean }[];
  totals: Record<string, { expected: string; invoiced: string | null; variance: string | null }>;
  sources: { departures: number; pob_from_report: number; transit_from_report: number };
  by_flight: { date: string; flight: string; flight_log_id: string; pob: number; transit: number; non_transit: number;
    pob_from: "H9" | "entered"; transit_from: "H9" | "entered"; entered_pob: number | null; entered_transit: number | null;
    taxes: Record<string, { expected: number; logged: number; variance: number; amount: string | null; invoiced: number | null }> }[];
  invoice: (ImportInfo & { invoice_no: string }) | null;
  invoices: InvoiceDoc[];
};
type CheckData = {
  station: { id: string; code: string }; month: string; sector: string; sectors: string[];
  imports: Partial<Record<"TRANSIT" | "POB", ImportInfo>>; flights: FlightCheck[]; issues: Issue[];
  errors: number; checks: number; open_errors: number; open_checks: number; by_status: Record<Status, number>;
  reconciliation: Reconciliation;
};
type HistoryRow = { at: string; by: string; action: string; detail: Record<string, string | number | boolean | null> };

const STATUS_LABEL: Record<Status, string> = { OPEN: "Open", INVESTIGATING: "Investigating", RESOLVED: "Resolved", ACCEPTED: "Accepted", DELETED: "Deleted" };
const STATUS_TONE: Record<Status, string> = { OPEN: "status-bad", INVESTIGATING: "status-warn", RESOLVED: "status-good", ACCEPTED: "status-info", DELETED: "" };
const prevMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); };
const monthName = (m: string) => new Date(m.slice(0, 7) + "-01T00:00:00Z").toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const dayName = (d: string) => new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", timeZone: "UTC" });
const stamp = (iso: string) => new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
const signedInt = (n: number | null | undefined) => n === null || n === undefined ? "–" : n > 0 ? `+${n}` : String(n);
const signedMoney = (v: string | null | undefined) => v === null || v === undefined ? "–" : Number(v) > 0 ? `+${money(v)}` : money(v);
type Tab = "issues" | "recon" | "flights" | "trail";
/** Filter choices that show a tax's SAARC (point-to-point) and non-SAARC (connecting) lines together. */
const TAX_GROUPS: Record<string, { label: string; codes: string[]; short: Record<string, string> }> = {
  "group:OW": { label: "OW travel tax (SAARC and non-SAARC)", codes: ["CAAB_OW", "CAAB_OW_ASIA"],
    short: { CAAB_OW: "OW SAARC (non-transit)", CAAB_OW_ASIA: "OW non-SAARC (transit)" } },
  "group:FATT": { label: "FATT (SAARC and non-SAARC)", codes: ["CAAB_FATT", "CAAB_FATT_AREA2"],
    short: { CAAB_FATT: "FATT area 3 SAARC (non-transit)", CAAB_FATT_AREA2: "FATT area 2 non-SAARC (transit)" } },
};

type DayRow = { day: number; flight: string; total: number; transit: number; chd: number; ar1: number; ar2: number; ar3: number; pax: number; check?: string };
type BillFlight = { date: string; flight: string; pax_saarc: number; pax_outside: number; infant_saarc: number; infant_outside: number;
  transit_saarc: number; transit_outside: number; others_saarc: number; others_outside: number; fee_saarc: number; fee_outside: number; amount: string };
type InvoiceDoc = ImportInfo & { kind: "P7P8" | "OW" | "FATT" | "OTHER"; invoice_no: string; to_check: number;
  details: { day_rows?: DayRow[]; flights?: BillFlight[]; rates?: unknown } };
const DOC_LABEL: Record<string, string> = { P7P8: "P7 / P8 bill (airport development & security fee)", OW: "OW tax (excise duty) sheet",
  FATT: "FATT / UT tax (foreign air travel tax) sheet", OTHER: "CAAB invoice (template layout)" };

export default function TransitCheck() {
  const me = useMe();
  const toast = useToast();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const stationId = params.get("station") ?? "";
  const month = /^\d{4}-\d{2}$/.test(params.get("month") ?? "") ? params.get("month")! : prevMonth();
  const tab = (["issues", "recon", "flights", "trail"].includes(params.get("tab") ?? "") ? params.get("tab") : "issues") as Tab;
  const key = ["transit-check", stationId, month];
  const base = `/stations/${stationId}/transit-check/${month}`;
  const q = useQuery({ queryKey: key, enabled: !!stationId, queryFn: () => api.get<CheckData>(base) });
  const trail = useQuery({ queryKey: [...key, "trail"], enabled: !!stationId && tab === "trail", queryFn: () => api.get<HistoryRow[]>(`${base}/history`) });
  const canImport = can(me, "transit.import");
  const [busy, setBusy] = useState<"" | "transit" | "pob" | "h9" | "invoice">("");
  const [error, setError] = useState("");
  const [show, setShow] = useState<"open" | "all" | "deleted">("open");
  const [clearingList, setClearingList] = useState(false);
  const [tax, setTax] = useState("");
  const [listNote, setListNote] = useState("");
  const [reviewing, setReviewing] = useState<Issue | null>(null);
  const [clearing, setClearing] = useState(false);
  const inputs = { h9: useRef<HTMLInputElement>(null), transit: useRef<HTMLInputElement>(null), pob: useRef<HTMLInputElement>(null), invoice: useRef<HTMLInputElement>(null) };
  const go = (next: Partial<{ month: string; tab: Tab }>) => setParams({ station: stationId, month: next.month ?? month, tab: next.tab ?? tab });

  const took = (data: CheckData) => {
    qc.setQueryData(key, data);
    qc.invalidateQueries({ queryKey: ["home"] });
    qc.invalidateQueries({ queryKey: [...key, "trail"] });
  };
  /** A report for another month than the one chosen: the page offers to import it there. */
  const [elsewhere, setElsewhere] = useState<{ kind: "transit" | "pob" | "h9" | "invoice"; file: File; month: string } | null>(null);
  const [checking, setChecking] = useState<InvoiceDoc | null>(null);
  const upload = async (kind: "transit" | "pob" | "h9" | "invoice", file?: File, into?: string) => {
    if (!file) return;
    setBusy(kind); setError(""); setElsewhere(null);
    const form = new FormData();
    form.append("file", file);
    const m = into ?? month;
    const at = `/stations/${stationId}/transit-check/${m}`;
    try {
      const data = await api.upload<CheckData>(kind === "invoice" ? `${at}/invoice` : `${at}/import?kind=${kind}`, form);
      if (into) {
        qc.setQueryData(["transit-check", stationId, into], data);
        go({ month: into });
      } else took(data);
      toast(`${file.name} imported for ${monthName(m)}.`);
    } catch (e) {
      const err = e as ApiError;
      setError(`${file.name}: ${err.message}`);
      const found = err.data?.detail?.month as string | undefined;
      if (found && found !== m) setElsewhere({ kind, file, month: found });
    } finally {
      setBusy("");
      const el = inputs[kind].current;
      if (el) el.value = "";
    }
  };
  const removeInvoice = async (kind: string) => {
    setBusy("invoice"); setError("");
    try {
      await api.del(`${base}/invoice/${kind}`);
      await q.refetch();
      qc.invalidateQueries({ queryKey: ["home"] });
      qc.invalidateQueries({ queryKey: [...key, "trail"] });
      toast(`The ${DOC_LABEL[kind]} was removed.`);
    }
    catch (e) { setError((e as ApiError).message); }
    finally { setBusy(""); }
  };

  /** Remove one H9 report of the month, or clear the month (both reports, the invoice and the statuses). */
  const clear = async (kind: "transit" | "pob" | "h9" | "all") => {
    setBusy(kind === "all" ? "invoice" : kind); setError("");
    try {
      await api.del(`${base}/imports?kind=${kind}`);
      await q.refetch();
      qc.invalidateQueries({ queryKey: ["home"] });
      qc.invalidateQueries({ queryKey: [...key, "trail"] });
      toast(kind === "all" ? `${monthName(month)} cleared.` : "The report was removed.");
    } catch (e) { setError((e as ApiError).message); }
    finally { setBusy(""); setClearing(false); }
  };

  if (!stationId) return <ErrorState error={new Error("Choose a station first.")} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const both = d && d.imports.TRANSIT && d.imports.POB;
  const rec = d?.reconciliation;

  const shown = (d?.issues ?? []).filter((i) => show === "deleted" ? i.status === "DELETED"
    : show === "all" ? i.status !== "DELETED" : i.status === "OPEN" || i.status === "INVESTIGATING");
  /** Delete one discrepancy, put one back, or clear the whole list shown. */
  const setStatus = async (keys: string[], status: Status, note = "") => {
    setBusy("invoice"); setError("");
    try {
      took(keys.length === 1 ? await api.put<CheckData>(`${base}/review`, { key: keys[0], status, note })
        : await api.put<CheckData>(`${base}/review/bulk`, { keys, status, note }));
      toast(status === "DELETED" ? `${keys.length} discrepanc${keys.length === 1 ? "y" : "ies"} deleted.` : "Put back on the list.");
    } catch (e) { setError((e as ApiError).message); }
    finally { setBusy(""); setClearingList(false); setListNote(""); }
  };
  const diff = (a: number | null | undefined, b: number | null | undefined) => a != null && b != null && a !== b;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Transit and tax check{d ? ` · ${d.station.code}` : ""}</h1>
          <p className="muted" style={{ margin: 0 }}>
            {d?.sector ?? ""} departures against H9's transit and POB reports, and CAAB's tax invoice against the tax the flights should pay.
          </p>
        </div>
        <div className="toolbar">
          <label className="sr-only" htmlFor="tc-month">Month</label>
          <input id="tc-month" type="month" className="fx-date" value={month} onChange={(e) => e.target.value && go({ month: e.target.value })} />
          {canImport && d && (Object.keys(d.imports).length > 0 || d.reconciliation.invoice) && (
            <button className="btn btn-danger" disabled={busy !== ""} onClick={() => setClearing(true)}>Clear all imports</button>)}
          <button className="btn" disabled={!d} onClick={() => saveBlob(`${base}/report.xlsx`, `${d?.station.code}_CAAB_reconciliation_${month}.xlsx`)}>
            Download report</button>
          <Link className="btn" to={`/station/flight-log?station=${stationId}`}>Daily flight log</Link>
        </div>
      </div>
      {error && <div className="notice notice-bad" role="alert">{error}
        {elsewhere && <> <button className="btn btn-primary" style={{ marginLeft: 10 }} disabled={busy !== ""}
          onClick={() => upload(elsewhere.kind, elsewhere.file, elsewhere.month)}>Import into {monthName(elsewhere.month)}</button></>}</div>}
      {!d || !rec ? <Loading label="Checking" /> : <>
        <div className="tc-imports">
          <section className="panel tc-import" aria-label="H9 DAC detail">
            <h2 className="panel-title">H9 DAC detail</h2>
            <p className="muted" style={{ marginTop: 0 }}>H9's own figures for {monthName(month)}: the CAAB documents and the flight log are reconciled against them.</p>
            <p className="muted" style={{ marginTop: 0 }}>One sheet for the month (e.g. MONTH OF OCT): a row per date with FROM DMM, FROM DOH … (outside SAARC,
              transit), TO KTM (SAARC), the total transit and the total POB. Excel or PDF.</p>
            {(() => {
              const info = d.imports.TRANSIT ?? d.imports.POB;
              const pob = d.imports.POB;
              return <>
                {info ? <p><strong>{info.file_name}</strong>: {info.rows} date(s){pob && pob.file_name !== info.file_name ? ` (POB from ${pob.file_name})` : ""}, imported {stamp(info.uploaded_at)}</p>
                  : <p className="muted">Not imported for {monthName(month)} yet.</p>}
                {info?.warnings.length ? <ul className="tc-warn">{info.warnings.map((w) => <li key={w}>{w}</li>)}</ul> : null}
                {canImport && <>
                  <input ref={inputs.h9} type="file" accept=".xlsx,.pdf" hidden onChange={(e) => upload("h9", e.target.files?.[0])} />
                  <div className="actions" style={{ justifyContent: "flex-start", marginTop: 0 }}>
                    <button className="btn" disabled={busy !== ""} onClick={() => inputs.h9.current?.click()}>
                      {busy === "h9" ? "Working…" : info ? "Import again" : "Import"}</button>
                    {info && <button className="btn btn-danger" disabled={busy !== ""} onClick={() => clear("h9")}>Remove</button>}
                  </div>
                </>}
              </>;
            })()}
          </section>
          <section className="panel tc-import" aria-label="CAAB tax invoice">
            <h2 className="panel-title">CAAB tax invoice</h2>
            <p className="muted" style={{ marginTop: 0 }}>Import each CAAB document of the month: the P7/P8 bill, the OW sheet and the FATT (UT) sheet,
              as PDF (scans are read) or Excel. Each is read and reconciled with the H9 detail.</p>
            {rec.invoices.length === 0 && <p className="muted">No CAAB document imported for {monthName(month)} yet.</p>}
            {rec.invoices.map((doc) => (
              <div key={doc.kind} className="tc-doc" data-testid={`tc-doc-${doc.kind}`}>
                <p style={{ margin: "0 0 4px" }}><strong>{DOC_LABEL[doc.kind]}</strong>{doc.invoice_no ? ` ${doc.invoice_no}` : ""}</p>
                <p className="muted" style={{ margin: 0 }}>{doc.file_name}: {doc.rows} line(s), imported {stamp(doc.uploaded_at)}</p>
                {doc.to_check > 0 && <p className="tc-bad" style={{ margin: "4px 0 0" }}>{doc.to_check} line(s) could not be read with certainty: check them.</p>}
                {doc.warnings.length ? <ul className="tc-warn">{doc.warnings.map((w) => <li key={w}>{w}</li>)}</ul> : null}
                <div className="actions" style={{ justifyContent: "flex-start", marginTop: 6 }}>
                  {doc.kind !== "OTHER" && <button className="btn" onClick={() => setChecking(doc)}>{canImport ? "Check lines" : "Lines read"}</button>}
                  {canImport && <button className="btn btn-danger" disabled={busy !== ""} onClick={() => removeInvoice(doc.kind)}>Remove</button>}
                </div>
              </div>
            ))}
            <div className="actions" style={{ justifyContent: "flex-start", marginTop: 8 }}>
              {canImport && <>
                <input ref={inputs.invoice} type="file" accept=".xlsx,.pdf" hidden onChange={(e) => upload("invoice", e.target.files?.[0])} />
                <button className="btn btn-primary" disabled={busy !== ""} onClick={() => inputs.invoice.current?.click()}>
                  {busy === "invoice" ? "Reading…" : "Import a document"}</button>
              </>}
              <button className="btn-link" onClick={() => saveBlob(`${base}/invoice-template`, `${d.station.code}_CAAB_invoice_template_${month}.xlsx`)}>
                Download template</button>
            </div>
          </section>
        </div>
        {checking && <CheckLines doc={checking} canEdit={canImport} base={base} onClose={() => setChecking(null)}
          onSaved={(data) => { took(data); setChecking(null); toast("The corrected lines were saved and reconciled again."); }} />}

        <div className={`notice ${!both && !rec.invoice ? "notice-info" : d.open_errors ? "notice-bad" : "notice-good"}`} role="status" data-testid="tc-summary">
          {!both ? `Import H9's DAC detail for ${monthName(month)} to check every flight. `
            : ""}
          {d.errors === 0 ? (both ? `Every ${d.sector} departure of ${monthName(month)} matches the reports${rec.invoice ? " and the invoice" : ""}.` : "")
            : `${d.open_errors} open discrepanc${d.open_errors === 1 ? "y" : "ies"} of ${d.errors} found`
              + ` (${d.by_status.INVESTIGATING} investigating, ${d.by_status.RESOLVED} resolved, ${d.by_status.ACCEPTED} accepted, ${d.by_status.DELETED} deleted).`}
          {d.open_checks > 0 && ` ${d.open_checks} tax line(s) to check.`}
        </div>

        <div className="tabs" role="tablist" aria-label="Check sections">
          {([["issues", "Discrepancies", d.open_errors + d.open_checks], ["recon", "Tax reconciliation", null],
             ["flights", "Passenger reconciliation", d.flights.length], ["trail", "Audit trail", null]] as [Tab, string, number | null][]).map(([t, label, n]) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => go({ tab: t })}>
              {label}{n !== null && <> <span className="count">{n}</span></>}</button>))}
        </div>

        {tab === "issues" && (
          <section className="panel" aria-labelledby="tc-issues">
            <div className="panel-title" style={{ display: "flex", alignItems: "center", gap: 12, justifyContent: "space-between" }}>
              <h2 id="tc-issues" className="panel-title" style={{ margin: 0 }}>Discrepancies</h2>
              <div className="tabs segment-tabs" role="group" aria-label="Show" style={{ background: "none", padding: 0, border: 0 }}>
                <button aria-pressed={show === "open"} onClick={() => setShow("open")}>Open and investigating</button>
                <button aria-pressed={show === "all"} onClick={() => setShow("all")}>All</button>
                <button aria-pressed={show === "deleted"} onClick={() => setShow("deleted")}>Deleted{d.by_status.DELETED ? ` (${d.by_status.DELETED})` : ""}</button>
                {canImport && show !== "deleted" && shown.length > 0 && (
                  <button className="btn btn-danger" style={{ marginLeft: 8 }} disabled={busy !== ""} onClick={() => setClearingList(true)}>Clear all</button>)}
              </div>
            </div>
            {shown.length === 0 ? <p className="muted" style={{ margin: "0 16px 16px" }}>
              {show === "deleted" ? "No discrepancy is deleted." : d.issues.length ? "Every discrepancy is resolved, accepted or deleted." : "Nothing to list."}</p> : (
              <div style={{ overflowX: "auto" }}>
                <table className="grid" aria-label="Discrepancies">
                  <thead><tr><th>Date</th><th>Flight</th><th>Found in</th><th>Discrepancy</th><th className="num">Expected</th>
                    <th className="num">Entered / billed</th><th className="num">Variance</th><th>Status</th><th /></tr></thead>
                  <tbody>{shown.map((i) => (
                    <tr key={i.key} data-testid="tc-issue">
                      <td>{i.source === "invoice" && !i.flight ? monthName(i.date) : dayName(i.date)}</td><td>{i.flight || "–"}</td>
                      <td>{i.source === "invoice" ? "Invoice" : i.level === "check" ? "Tax line" : "H9 reports"}</td>
                      <td className="wrap">{i.message}{i.note && <div className="muted" style={{ fontSize: 13 }}>Note: {i.note}</div>}</td>
                      <td className="num">{i.expected ?? "–"}</td><td className="num">{i.entered ?? "–"}</td>
                      <td className={`num ${i.variance ? "tc-bad" : ""}`}>{signedInt(i.variance)}
                        {i.amount_variance && Number(i.amount_variance) !== 0 && <div style={{ fontSize: 12 }}>{i.currency} {signedMoney(i.amount_variance)}</div>}</td>
                      <td>{canImport
                        ? <button className={`status ${STATUS_TONE[i.status]}`} style={{ cursor: "pointer" }} onClick={() => setReviewing(i)}
                                  aria-label={`Status ${STATUS_LABEL[i.status]}: change`}><span className="status-mark" aria-hidden="true" />{STATUS_LABEL[i.status]}</button>
                        : <span className={`status ${STATUS_TONE[i.status]}`}><span className="status-mark" aria-hidden="true" />{STATUS_LABEL[i.status]}</span>}</td>
                      <td style={{ whiteSpace: "nowrap" }}>{i.flight_log_id || i.flight ? <Link to={`/station/flight-log?station=${stationId}&date=${i.date}`}>Open</Link> : null}
                        {canImport && (i.status === "DELETED"
                          ? <button className="btn-link" style={{ marginLeft: 10 }} disabled={busy !== ""} onClick={() => setStatus([i.key], "OPEN")}>Put back</button>
                          : <button className="btn-link" style={{ marginLeft: 10, color: "var(--bad)" }} disabled={busy !== ""}
                                    aria-label={`Delete: ${i.message}`} onClick={() => setStatus([i.key], "DELETED")}>Delete</button>)}</td>
                    </tr>))}</tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === "recon" && (
          <section className="panel" aria-labelledby="tc-recon">
            <h2 id="tc-recon" className="panel-title">CAAB tax, {monthName(month)}: expected against invoiced</h2>
            <p className="muted" style={{ margin: "0 16px 10px" }}>
              Expected from {rec.sources.departures} {d.sector} departure(s): POB from H9's POB report on {rec.sources.pob_from_report},
              connecting passengers from the transit report on {rec.sources.transit_from_report} (otherwise as the station entered them),
              priced at the CAAB rates held in Rates and costs for each flight date. Infants are not head-counted, so they are not in the POB and pay no tax.
            </p>
            <div className="toolbar" style={{ margin: "0 16px 10px", justifyContent: "flex-start" }}>
              <label htmlFor="tc-tax" style={{ fontWeight: 600 }}>Tax</label>
              <select id="tc-tax" value={tax} onChange={(e) => setTax(e.target.value)} style={{ minWidth: 320 }}>
                <option value="">All taxes (month totals)</option>
                <optgroup label="Both SAARC and non-SAARC">
                  {Object.entries(TAX_GROUPS).map(([k, g]) => <option key={k} value={k}>{g.label}</option>)}
                </optgroup>
                <optgroup label="One tax">
                  {rec.lines.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
                </optgroup>
              </select>
              {tax && <button className="btn-link" onClick={() => setTax("")}>Show all taxes</button>}
            </div>
            <div style={{ overflowX: "auto" }}>
              <table className="grid" aria-label="Tax reconciliation">
                <thead><tr><th>Tax</th><th>Who pays</th><th>Rate</th><th className="num">Expected pax</th><th className="num">Logged by station</th>
                  <th className="num">Invoiced pax</th><th className="num">Pax variance</th><th className="num">Expected tax</th>
                  <th className="num">Invoiced tax</th><th className="num">Financial variance</th></tr></thead>
                <tbody>
                  {rec.lines.filter((l) => !tax || (TAX_GROUPS[tax]?.codes ?? [tax]).includes(l.code)).map((l) => (
                    <tr key={l.code} data-testid={`recon-${l.code}`}>
                      <td>{l.label}</td><td className="wrap muted">{l.basis}</td>
                      <td>{l.rates.length ? `${l.currency} ${l.rates.join(" / ")}` : <span className="muted">no rate</span>}</td>
                      <td className="num">{l.expected_pax}</td>
                      <td className={`num ${l.logged_pax !== l.expected_pax ? "tc-warnc" : ""}`}>{l.logged_pax}</td>
                      <td className="num">{l.invoiced_pax ?? "–"}</td>
                      <td className={`num ${l.pax_variance ? "tc-bad" : ""}`}>{signedInt(l.pax_variance)}</td>
                      <td className="num">{money(l.expected_amount)}</td>
                      <td className="num">{l.invoiced_amount === null ? "–" : money(l.invoiced_amount)}</td>
                      <td className={`num ${l.amount_variance && Number(l.amount_variance) !== 0 ? "tc-bad" : ""}`}>{signedMoney(l.amount_variance)}</td>
                    </tr>))}
                  {!tax && rec.unmatched.map((u, n) => (
                    <tr key={`u${n}`}><td colSpan={5}>Not matched: {u.text}</td><td className="num">{u.pax}</td><td /><td />
                      <td className="num">{money(u.amount)}</td><td className="num tc-bad">{signedMoney(u.amount)}</td></tr>))}
                </tbody>
                <tfoot>{!tax && Object.entries(rec.totals).map(([cur, t]) => (
                  <tr key={cur}><th colSpan={7} style={{ textAlign: "right" }}>Total {cur}</th><th className="num">{money(t.expected)}</th>
                    <th className="num">{t.invoiced === null ? "–" : money(t.invoiced)}</th>
                    <th className={`num ${t.variance && Number(t.variance) !== 0 ? "tc-bad" : ""}`} data-testid={`total-${cur}`}>{signedMoney(t.variance)}</th></tr>))}
                </tfoot>
              </table>
            </div>
            {!rec.invoice && <p className="muted" style={{ margin: "10px 16px 16px" }}>Import CAAB's invoice for {monthName(month)} to compare.</p>}
            {tax && (() => {
              const codes = TAX_GROUPS[tax]?.codes ?? [tax];
              const lines = codes.map((c) => rec.lines.find((l) => l.code === c)!).filter(Boolean);
              const flights = rec.by_flight;
              const byInvoice = flights.some((f) => codes.some((c) => f.taxes[c]?.invoiced != null));
              const short = (c: string) => TAX_GROUPS[tax] ? TAX_GROUPS[tax].short[c] : "";
              const sum = (c: string, k: "expected" | "logged" | "variance") => flights.reduce((t, f) => t + (f.taxes[c]?.[k] ?? 0), 0);
              const sumInv = (c: string) => flights.reduce((t, f) => t + (f.taxes[c]?.invoiced ?? 0), 0);
              const amt = (f: typeof flights[number]) => codes.reduce((t, c) => t + Number(f.taxes[c]?.amount ?? 0), 0);
              const cur = lines[0]?.currency ?? "";
              const title = TAX_GROUPS[tax]?.label ?? lines[0]?.label;
              return <>
                <h3 style={{ margin: "18px 16px 4px" }}>{title}, flight by flight</h3>
                <p className="muted" style={{ margin: "0 16px 8px" }}>{lines.map((l) => `${short(l.code) || l.label}: ${l.basis}`).join(". ")}.
                  Total POB and transit pax from H9's reports where imported, otherwise as entered.
                  Variance = logged by station − expected{byInvoice ? "; invoice variance = invoiced − expected" : ""}.</p>
                <div style={{ overflowX: "auto" }}>
                  <table className="grid" aria-label={`${title} by flight`}>
                    <thead>
                      {codes.length > 1 && <tr><th colSpan={5} />{codes.map((c) => <th key={c} colSpan={byInvoice ? 5 : 3} className="num">{short(c)}</th>)}<th colSpan={2} /></tr>}
                      <tr><th>Date</th><th>Flight</th><th className="num">Total POB</th><th className="num">Transit pax</th><th className="num">Non-transit pax</th>
                        {codes.map((c) => <Fragment key={c}>
                          <th className="num">Expected pax</th><th className="num">Logged</th><th className="num">Variance</th>
                          {byInvoice && <><th className="num">Invoiced</th><th className="num">Invoice var.</th></>}</Fragment>)}
                        <th className="num">Expected tax ({cur})</th><th /></tr>
                    </thead>
                    <tbody>{flights.map((f) => (
                      <tr key={f.flight_log_id} data-testid="tax-flight">
                        <td>{dayName(f.date)}</td><td>{f.flight}</td>
                        <td className="num" title={f.pob_from === "H9" ? "From H9's POB report" : "As entered"}>{f.pob}{f.pob_from === "entered" && <span className="muted"> *</span>}</td>
                        <td className="num" title={f.transit_from === "H9" ? "From H9's transit report" : "As entered"}>{f.transit}{f.transit_from === "entered" && <span className="muted"> *</span>}</td>
                        <td className="num">{f.non_transit}</td>
                        {codes.map((c) => {
                          const t = f.taxes[c];
                          const invVar = t?.invoiced != null ? t.invoiced - t.expected : null;
                          return <Fragment key={c}>
                            <td className="num">{t?.expected ?? "–"}</td><td className="num">{t?.logged ?? "–"}</td>
                            <td className={`num ${t?.variance ? "tc-bad" : ""}`}>{signedInt(t?.variance)}</td>
                            {byInvoice && <><td className="num">{t?.invoiced ?? "–"}</td><td className={`num ${invVar ? "tc-bad" : ""}`}>{signedInt(invVar)}</td></>}
                          </Fragment>;
                        })}
                        <td className="num">{money(amt(f).toFixed(2))}</td>
                        <td><Link to={`/station/flight-log?station=${stationId}&date=${f.date}`}>Open</Link></td>
                      </tr>))}</tbody>
                    <tfoot><tr><th colSpan={5}>Total, {flights.length} flight(s)</th>
                      {codes.map((c) => <Fragment key={c}>
                        <th className="num">{sum(c, "expected")}</th><th className="num">{sum(c, "logged")}</th>
                        <th className={`num ${sum(c, "variance") ? "tc-bad" : ""}`}>{signedInt(sum(c, "variance"))}</th>
                        {byInvoice && <><th className="num">{sumInv(c)}</th><th className="num">{signedInt(sumInv(c) - sum(c, "expected"))}</th></>}</Fragment>)}
                      <th className="num">{money(flights.reduce((t, f) => t + amt(f), 0).toFixed(2))}</th><th /></tr></tfoot>
                  </table>
                </div>
                <p className="muted" style={{ margin: "6px 16px 16px", fontSize: 13 }}>* as entered in the flight log (no H9 report imported for it).</p>
              </>;
            })()}
            {rec.flights.length > 0 && <>
              <h3 style={{ margin: "18px 16px 8px" }}>By flight</h3>
              <table className="grid" aria-label="Invoice by flight">
                <thead><tr><th>Date</th><th>Flight</th><th>Tax</th><th className="num">Expected</th><th className="num">Invoiced</th><th className="num">Variance</th></tr></thead>
                <tbody>{rec.flights.map((f, n) => (
                  <tr key={n}><td>{dayName(f.date)}</td><td>{f.flight}{!f.in_system && <span className="muted"> (not entered)</span>}</td>
                    <td>{rec.lines.find((l) => l.code === f.code)?.label}</td><td className="num">{f.expected_pax}</td><td className="num">{f.invoiced_pax}</td>
                    <td className={`num ${f.variance ? "tc-bad" : ""}`}>{signedInt(f.variance)}</td></tr>))}</tbody>
              </table>
            </>}
          </section>
        )}

        {tab === "flights" && (
          <section className="panel" aria-labelledby="tc-flights">
            <h2 id="tc-flights" className="panel-title">Passenger reconciliation, {d.sector} departures of {monthName(month)}</h2>
            <p className="muted" style={{ margin: "0 16px 10px" }}>
              Each flight as entered in the flight log, against H9's POB report and transit report. Non-transit pax = total POB of the flight
              less its transit pax; they pay OW and FATT at the SAARC rate, the transit pax at the Middle East rate. Infants are not in the POB.
            </p>
            {d.flights.length === 0 ? <p className="muted" style={{ margin: "0 16px 16px" }}>No {d.sector} departures are entered for this month.</p> : (
              <div style={{ overflowX: "auto" }}>
                <table className="grid tc-table" aria-label="Passenger reconciliation">
                  <thead>
                    <tr><th rowSpan={2}>Date</th><th rowSpan={2}>Flight</th><th colSpan={3} className="num">Total POB</th>
                      <th colSpan={3} className="num">Transit pax (outside SAARC)</th><th colSpan={3} className="num">Non-transit pax (POB − transit)</th>
                      <th rowSpan={2}>H9 transit by destination</th><th rowSpan={2} className="num">Infant</th><th rowSpan={2} /></tr>
                    <tr>{Array.from({ length: 3 }).flatMap((_x, n) => [
                      <th key={`e${n}`} className="num tc-sub">entered</th>, <th key={`h${n}`} className="num tc-sub">H9</th>,
                      <th key={`d${n}`} className="num tc-sub">difference</th>])}</tr>
                  </thead>
                  <tbody>{d.flights.map((f) => {
                    const trio = (a: number | null, b: number | null, label: string) => {
                      const bad = diff(a, b);
                      return <><td className={`num ${bad ? "tc-bad" : ""}`} aria-label={`${label} entered`}>{a ?? "–"}</td>
                        <td className={`num tc-rep ${bad ? "tc-bad" : ""}`} aria-label={`${label} H9`}>{b ?? "–"}</td>
                        <td className={`num ${bad ? "tc-bad" : ""}`} aria-label={`${label} difference`}>{a != null && b != null ? signedInt(a - b) : "–"}</td></>;
                    };
                    const h9Transit = f.report.transit ?? (d.imports.TRANSIT ? 0 : null);
                    const h9Non = f.report.pob != null && h9Transit != null ? f.report.pob - h9Transit : null;
                    const bySector = Object.entries(f.report.sectors ?? {}).filter(([, n]) => n).map(([s, n]) => `${s} ${n}`).join(", ");
                    return (
                      <tr key={f.flight_log_id} data-testid="recon-flight">
                        <td>{dayName(f.date)}</td><td>{f.flight}</td>
                        {trio(f.entered.pob, f.report.pob, "Total POB")}
                        {trio(f.entered.transit, h9Transit, "Transit pax")}
                        {trio(f.entered.p2p, h9Non, "Non-transit pax")}
                        <td className="muted">{bySector || (d.imports.TRANSIT ? "none" : "–")}</td>
                        <td className="num">{f.entered.infant ?? 0}</td>
                        <td>{f.errors ? <span className="status status-bad"><span className="status-mark" aria-hidden="true" />{f.errors}</span>
                          : both ? <span className="status status-good"><span className="status-mark" aria-hidden="true" />Matches</span> : null}</td>
                      </tr>);
                  })}</tbody>
                  <tfoot>{(() => {
                    const sum = (pick: (f: FlightCheck) => number | null) => d.flights.reduce((t, f) => t + (pick(f) ?? 0), 0);
                    const eP = sum((f) => f.entered.pob), hP = sum((f) => f.report.pob), eT = sum((f) => f.entered.transit), hT = sum((f) => f.report.transit);
                    return <tr><th colSpan={2}>Flights entered, total</th>
                      <th className="num">{eP}</th><th className="num">{hP}</th><th className="num">{signedInt(eP - hP)}</th>
                      <th className="num">{eT}</th><th className="num">{hT}</th><th className="num">{signedInt(eT - hT)}</th>
                      <th className="num">{eP - eT}</th><th className="num">{hP - hT}</th><th className="num">{signedInt(eP - eT - (hP - hT))}</th>
                      <th colSpan={3} /></tr>;
                  })()}</tfoot>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === "trail" && (
          <section className="panel" aria-labelledby="tc-trail">
            <h2 id="tc-trail" className="panel-title">Audit trail, {monthName(month)}</h2>
            {trail.isLoading ? <Loading label="Loading" /> : trail.isError ? <ErrorState error={trail.error} /> : !trail.data?.length
              ? <p className="muted" style={{ margin: "0 16px 16px" }}>Nothing imported or changed for this month yet.</p>
              : <HistoryTable rows={trail.data} />}
          </section>
        )}
      </>}
      {clearing && (
        <Dialog title={`Clear ${monthName(month)}?`} onClose={() => setClearing(false)}>
          <p style={{ marginTop: 0 }}>This removes everything imported for {monthName(month)}: the H9 transit report, the POB report and the
            CAAB invoice, and the status and notes of every discrepancy. The flight log is not changed. The audit trail keeps a record of what was removed.</p>
          <div className="actions">
            <button className="btn" onClick={() => setClearing(false)}>Cancel</button>
            <button className="btn btn-primary" disabled={busy !== ""} onClick={() => clear("all")}>{busy ? "Clearing…" : "Clear all"}</button>
          </div>
        </Dialog>
      )}
      {clearingList && (
        <Dialog title="Clear all discrepancies?" onClose={() => setClearingList(false)}>
          <p style={{ marginTop: 0 }}>This deletes the {shown.length} discrepanc{shown.length === 1 ? "y" : "ies"} listed. They leave the list and the Home task.
            Each stays in the audit trail and can be put back from "Deleted". The imported reports and the flight log are not changed;
            to remove the imported files as well, use Clear all imports at the top of the page.</p>
          <Field label="Note (optional)">{(p) => <input {...p} maxLength={500} value={listNote} onChange={(e) => setListNote(e.target.value)} />}</Field>
          <div className="actions">
            <button className="btn" onClick={() => setClearingList(false)}>Cancel</button>
            <button className="btn btn-primary" disabled={busy !== ""} onClick={() => setStatus(shown.map((i) => i.key), "DELETED", listNote.trim())}>
              {busy ? "Clearing…" : `Delete ${shown.length}`}</button>
          </div>
        </Dialog>
      )}
      {reviewing && <ReviewDialog issue={reviewing} base={base} onClose={() => setReviewing(null)}
        onSaved={(data) => { took(data); setReviewing(null); toast("Status saved."); }} />}
    </>
  );
}

function describe(h: HistoryRow): string {
  const x = h.detail;
  const doc = DOC_LABEL[String(x.kind ?? "OTHER")] ?? "CAAB invoice";
  if (h.action === "discrepancy.status")
    return `${STATUS_LABEL[x.from as Status] ?? x.from} → ${STATUS_LABEL[x.to as Status] ?? x.to}${x.flight ? ` · ${x.flight} ${x.date}` : ""}: ${x.message}${x.note ? ` · Note: ${x.note}` : ""}`;
  if (h.action === "tax_invoice.imported") return `${doc} ${x.invoice_no || ""} imported from ${x.file} (${x.rows} lines${x.to_check ? `, ${x.to_check} to check` : ""})${x.replaced ? ", replacing the earlier one" : ""}`;
  if (h.action === "tax_invoice.removed") return `${doc} ${x.invoice_no || ""} (${x.file}) removed`;
  if (h.action === "tax_invoice.corrected") return `${doc} corrected: ${((x.changes as unknown as string[] | undefined) ?? []).join("; ") || "no change"}${x.note ? ` (${x.note})` : ""}`;
  if (h.action === "transit.cleared")
    return `${x.kind === "all" ? "Month cleared" : x.kind === "pob" ? "POB report removed" : "H9 transit report removed"}: ${
      (x.removed as unknown as string[] | null)?.join(", ") || "nothing imported"}${x.statuses_cleared ? `; ${x.statuses_cleared} status(es) cleared` : ""}`;
  if (h.action === "transit.imported") return `${x.kind === "POB" ? "POB report" : "H9 transit report"} imported from ${x.file} (${x.rows} rows)`;
  return h.action;
}

function HistoryTable({ rows }: { rows: HistoryRow[] }) {
  return (
    <table className="grid" aria-label="Audit trail">
      <thead><tr><th>When</th><th>Who</th><th>What</th></tr></thead>
      <tbody>{rows.map((h, n) => <tr key={n}><td style={{ whiteSpace: "nowrap" }}>{stamp(h.at)}</td><td>{h.by}</td><td className="wrap">{describe(h)}</td></tr>)}</tbody>
    </table>
  );
}

function ReviewDialog({ issue, base, onClose, onSaved }: { issue: Issue; base: string; onClose: () => void; onSaved: (d: CheckData) => void }) {
  const [status, setStatus] = useState<Status>(issue.status === "OPEN" ? "INVESTIGATING" : issue.status);
  const [note, setNote] = useState(issue.note);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const hist = useQuery({ queryKey: ["discrepancy-history", base, issue.key],
    queryFn: () => api.get<HistoryRow[]>(`${base}/history?key=${encodeURIComponent(issue.key)}`) });
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if ((status === "RESOLVED" || status === "ACCEPTED") && !note.trim()) {
      setError(status === "RESOLVED" ? "Say how it was resolved (e.g. the credit note or the corrected entry)." : "Say why the difference is accepted.");
      return;
    }
    setBusy(true);
    try { onSaved(await api.put<CheckData>(`${base}/review`, { key: issue.key, status, note: note.trim() })); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  };
  return (
    <Dialog title="Discrepancy status" onClose={onClose} wide>
      <p style={{ marginTop: 0 }}>{issue.flight && <strong>{issue.flight} {issue.date}: </strong>}{issue.message}</p>
      <form onSubmit={submit} noValidate>
        <Field label="Status">
          {(p) => <select {...p} value={status} onChange={(e) => setStatus(e.target.value as Status)}>
            {(Object.keys(STATUS_LABEL) as Status[]).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>}
        </Field>
        <Field label="Note" error={error} hint="Resolved: how it was put right. Accepted: why the difference stands (e.g. exempt passengers).">
          {(p) => <textarea {...p} rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}
        </Field>
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save status"}</button>
        </div>
      </form>
      <h3 style={{ marginBottom: 6 }}>History</h3>
      {hist.isLoading ? <Loading label="Loading" /> : !hist.data?.length ? <p className="muted">No changes yet: open since the check found it.</p>
        : <HistoryTable rows={hist.data} />}
    </Dialog>
  );
}


/** The lines read from a CAAB document, to compare with the paper and correct. */
function CheckLines({ doc, canEdit, base, onClose, onSaved }: { doc: InvoiceDoc; canEdit: boolean; base: string;
  onClose: () => void; onSaved: (d: CheckData) => void }) {
  const [rows, setRows] = useState<(DayRow | BillFlight)[]>(() => structuredClone(doc.kind === "P7P8" ? doc.details.flights ?? [] : doc.details.day_rows ?? []));
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const cols: [string, string][] = doc.kind === "P7P8"
    ? [["date", "Date"], ["flight", "Flight"], ["pax_saarc", "Pax SAARC"], ["pax_outside", "Pax outside"], ["infant_saarc", "Infant SAARC"],
       ["infant_outside", "Infant outside"], ["transit_saarc", "Transit SAARC"], ["transit_outside", "Transit outside"],
       ["fee_saarc", "Fee-paying SAARC"], ["fee_outside", "Fee-paying outside"], ["amount", "Amount USD"]]
    : [["day", "Day"], ["flight", "Flight"], ["total", "Total No of Pax"], ["transit", "Transit"], ["chd", "CHD"], ["ar1", "Ar-1 (outside SAARC)"],
       ["ar2", "Ar-2 (SAARC)"], ["ar3", "Ar-3"], ["pax", "Total pax"]];
  const set = (i: number, k: string, v: string) => setRows((r) => r.map((x, j) => j === i ? { ...x, [k]: k === "flight" || k === "date" || k === "amount" ? v : Number(v) } : x));
  const save = async () => {
    setSaving(true); setErr("");
    try {
      const details = doc.kind === "P7P8" ? { ...doc.details, flights: rows } : { ...doc.details, day_rows: rows };
      onSaved(await api.put<CheckData>(`${base}/invoice/${doc.kind}`, { details, note }));
    } catch (e) { setErr((e as ApiError).message); } finally { setSaving(false); }
  };
  return (
    <Dialog title={`${DOC_LABEL[doc.kind]}: lines read`} onClose={onClose} wide>
        <p className="muted" style={{ marginTop: 0 }}>Compare with the paper. Rows in red could not be read with certainty{canEdit ? "; correct any box and save" : ""}.</p>
        {err && <div className="notice notice-bad" role="alert">{err}</div>}
        <div style={{ maxHeight: "60vh", overflow: "auto" }}>
          <table className="table tc-lines">
            <thead><tr>{cols.map(([, h]) => <th key={h}>{h}</th>)}<th>Read</th></tr></thead>
            <tbody>{rows.map((r, i) => {
              const flag = (r as DayRow).check;
              return (
                <tr key={i} className={flag ? "tc-flag" : ""}>
                  {cols.map(([k]) => <td key={k}>{canEdit && k !== "day" && k !== "date"
                    ? <input className="tc-cell" aria-label={`${k} row ${i + 1}`} value={String((r as Record<string, unknown>)[k] ?? "")}
                        inputMode={k === "flight" ? "text" : "decimal"} onChange={(e) => set(i, k, e.target.value)} />
                    : String((r as Record<string, unknown>)[k] ?? "")}</td>)}
                  <td className={flag ? "tc-bad" : "muted"}>{flag ? "check" : "ok"}</td>
                </tr>);
            })}</tbody>
          </table>
        </div>
        {canEdit && <label className="field" style={{ marginTop: 10 }}>Note for the audit trail
          <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="e.g. day 12 Ar-2 corrected from the paper" /></label>}
        <div className="actions">
          <button className="btn" onClick={onClose}>Close</button>
          {canEdit && <button className="btn btn-primary" disabled={saving} onClick={save}>{saving ? "Saving…" : "Save corrections"}</button>}
        </div>
    </Dialog>
  );
}
