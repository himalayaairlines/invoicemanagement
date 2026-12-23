import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError, money, saveBlob } from "../api";
import { can, Dialog, ErrorState, Field, Loading, useMe, useToast } from "../ui";
import CaabReconciliation from "./CaabReconciliation";
import CaabPapers, { type DocView } from "./CaabPapers";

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
  documents: DocView[];
};
type HistoryRow = { at: string; by: string; action: string; detail: Record<string, string | number | boolean | null> };

const STATUS_LABEL: Record<Status, string> = { OPEN: "Open", INVESTIGATING: "Investigating", RESOLVED: "Resolved", ACCEPTED: "Accepted", DELETED: "Deleted" };
const prevMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); };
const monthName = (m: string) => new Date(m.slice(0, 7) + "-01T00:00:00Z").toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const dayName = (d: string) => new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", timeZone: "UTC" });
const stamp = (iso: string) => new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
const signedInt = (n: number | null | undefined) => n === null || n === undefined ? "–" : n > 0 ? `+${n}` : String(n);
const signedMoney = (v: string | null | undefined) => v === null || v === undefined ? "–" : Number(v) > 0 ? `+${money(v)}` : money(v);
type Tab = "caab" | "recon" | "trail";
/** Filter choices that show a tax's SAARC (point-to-point) and non-SAARC (connecting) lines together. */
const TAX_GROUPS: Record<string, { label: string; codes: string[]; short: Record<string, string> }> = {
  "group:OW": { label: "OW travel tax (SAARC and non-SAARC)", codes: ["CAAB_OW", "CAAB_OW_ASIA"],
    short: { CAAB_OW: "OW SAARC (non-transit)", CAAB_OW_ASIA: "OW non-SAARC (transit)" } },
  "group:FATT": { label: "FATT (SAARC and non-SAARC)", codes: ["CAAB_FATT", "CAAB_FATT_AREA2"],
    short: { CAAB_FATT: "FATT area 3 SAARC (non-transit)", CAAB_FATT_AREA2: "FATT area 2 non-SAARC (transit)" } },
  "group:P7": { label: "P7 airport development fee (SAARC and non-SAARC)", codes: ["CAAB_P7", "CAAB_P7_NS"],
    short: { CAAB_P7: "P7 SAARC (non-transit + infants)", CAAB_P7_NS: "P7 non-SAARC (transit)" } },
  "group:P8": { label: "P8 passenger security fee (SAARC and non-SAARC)", codes: ["CAAB_P8", "CAAB_P8_NS"],
    short: { CAAB_P8: "P8 SAARC (non-transit + infants)", CAAB_P8_NS: "P8 non-SAARC (transit)" } },
};

type DayRow = { day: number; flight: string; total: number; transit: number; chd: number; ar1: number; ar2: number; ar3: number; pax: number; check?: string };
type BillFlight = { date: string; flight: string; pax_saarc: number; pax_outside: number; infant_saarc: number; infant_outside: number;
  transit_saarc: number; transit_outside: number; others_saarc: number; others_outside: number; fee_saarc: number; fee_outside: number; amount: string };
type EmbFlight = { date: string; flight: string; pax: number; infant: number; transit: number; others: number; fee: number; amount: string };
type InvoiceDoc = ImportInfo & { kind: "P7P8" | "EMB" | "OW" | "FATT" | "OTHER"; invoice_no: string; to_check: number;
  details: { day_rows?: DayRow[]; flights?: (BillFlight | EmbFlight)[]; rates?: unknown } };
const DOC_LABEL: Record<string, string> = { P7P8: "P7 / P8 bill (airport development & security fee)",
  EMB: "BD embarkation fee bill (with E5 VAT)", OW: "OW tax (excise duty) sheet",
  FATT: "FATT / UT tax (foreign air travel tax) sheet", OTHER: "CAAB invoice (template layout)" };

export default function TransitCheck() {
  const me = useMe();
  const toast = useToast();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const stationId = params.get("station") ?? "";
  const month = /^\d{4}-\d{2}$/.test(params.get("month") ?? "") ? params.get("month")! : prevMonth();
  // Two reconciliations (passengers; tax with passengers) and the history. Old links to Discrepancies or Passenger reconciliation open the nearest.
  const asked = ({ issues: "caab", flights: "caab" } as Record<string, string>)[params.get("tab") ?? ""] ?? params.get("tab") ?? "";
  const tab = (["caab", "recon", "trail"].includes(asked) ? asked : "caab") as Tab;
  const key = ["transit-check", stationId, month];
  const base = `/stations/${stationId}/transit-check/${month}`;
  const q = useQuery({ queryKey: key, enabled: !!stationId, queryFn: () => api.get<CheckData>(base) });
  const trail = useQuery({ queryKey: [...key, "trail"], enabled: !!stationId && tab === "trail", queryFn: () => api.get<HistoryRow[]>(`${base}/history`) });
  const canImport = can(me, "transit.import");
  const [busy, setBusy] = useState<"" | "transit" | "pob" | "h9" | "invoice">("");
  const [error, setError] = useState("");
  const show = "open" as "open" | "all" | "deleted";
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
  const [elsewhere, setElsewhere] = useState<{ kind: "transit" | "pob" | "h9" | "invoice"; file: File; month: string; expect?: string } | null>(null);
  const [checking, setChecking] = useState<InvoiceDoc | null>(null);
  const [slotBusy, setSlotBusy] = useState("");
  const upload = async (kind: "transit" | "pob" | "h9" | "invoice", file?: File, into?: string, expect?: string) => {
    if (!file) return;
    setBusy(kind); setError(""); setElsewhere(null);
    const form = new FormData();
    form.append("file", file);
    if (expect) form.append("expect", expect);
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
      if (found && found !== m) setElsewhere({ kind, file, month: found, expect });
    } finally {
      setBusy("");
      const el = inputs[kind].current;
      if (el) el.value = "";
      setSlotBusy("");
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

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Invoice reconciliation{d ? ` · ${d.station.code}` : ""}</h1>
          <p className="muted" style={{ margin: 0 }}>
            {d?.sector ?? ""} departures against H9's transit and POB reports, and CAAB's tax invoice against the tax the flights should pay.
          </p>
        </div>
        <div className="toolbar">
          {stationId && <InvoiceSwitch stationId={stationId} month={month} />}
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
          onClick={() => upload(elsewhere.kind, elsewhere.file, elsewhere.month, elsewhere.expect)}>Import into {monthName(elsewhere.month)}</button></>}</div>}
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
        </div>
        <CaabPapers month={month} monthName={monthName(month)} docs={rec.invoices} views={d.documents} canImport={canImport}
          busy={busy !== ""} slotBusy={slotBusy}
          onImport={(kind, file) => { setSlotBusy(kind); upload("invoice", file, undefined, kind); }}
          onRemove={removeInvoice} onCheck={(doc) => setChecking(doc as InvoiceDoc)}
          other={<>
            {rec.invoices.filter((x) => x.kind === "OTHER").map((doc) => (
              <div key={doc.kind} className="tc-doc" data-testid="tc-doc-OTHER">
                <p style={{ margin: "0 0 4px" }}><strong>{DOC_LABEL.OTHER}</strong>{doc.invoice_no ? ` ${doc.invoice_no}` : ""}</p>
                <p className="muted" style={{ margin: 0 }}>{doc.file_name}: {doc.rows} line(s), imported {stamp(doc.uploaded_at)}</p>
                {doc.warnings.length ? <ul className="tc-warn">{doc.warnings.map((w) => <li key={w}>{w}</li>)}</ul> : null}
                {canImport && <div className="actions" style={{ justifyContent: "flex-start", marginTop: 6 }}>
                  <button className="btn btn-danger" disabled={busy !== ""} onClick={() => removeInvoice(doc.kind)}>Remove</button></div>}
              </div>))}
            <div className="actions" style={{ justifyContent: "flex-start", marginTop: 4 }}>
              {canImport && <>
                <input ref={inputs.invoice} type="file" accept=".xlsx,.pdf" hidden onChange={(e) => upload("invoice", e.target.files?.[0])} />
                <button className="btn" disabled={busy !== ""} onClick={() => inputs.invoice.current?.click()}>
                  {busy === "invoice" && !slotBusy ? "Reading…" : "Import any CAAB document"}</button>
              </>}
              <button className="btn-link" onClick={() => saveBlob(`${base}/invoice-template`, `${d.station.code}_CAAB_invoice_template_${month}.xlsx`)}>
                Download template (other invoices in Excel)</button>
            </div>
          </>} />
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
          {([["caab", "CAAB reconciliation"], ["recon", "Tax reconciliation"]] as [Tab, string][]).map(([t, label]) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => go({ tab: t })}>{label}</button>))}
          <button className="btn-link" style={{ marginLeft: "auto" }} aria-pressed={tab === "trail"}
            onClick={() => go({ tab: tab === "trail" ? "caab" : "trail" })}>{tab === "trail" ? "Close history" : "History"}</button>
        </div>

        {tab === "caab" && <CaabReconciliation stationId={stationId} month={month} version={q.dataUpdatedAt} />}

        {tab === "recon" && <CaabReconciliation mode="tax" stationId={stationId} month={month} version={q.dataUpdatedAt} />}

        {tab === "recon" && (
          <section className="panel" aria-labelledby="tc-recon">
            <h2 id="tc-recon" className="panel-title">CAAB tax by tax line, {monthName(month)}: expected against invoiced</h2>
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

        {tab === "trail" && (
          <section className="panel" aria-labelledby="tc-trail">
            <h2 id="tc-trail" className="panel-title">History, {monthName(month)}</h2>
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
  if (h.action === "caab_rec.verified") return `CAAB reconciliation: ${x.dates} matched date(s) verified`;
  if (h.action === "caab_rec.changed") {
    const c = (x.changes ?? {}) as unknown as Record<string, { from: unknown; to: unknown; flight_log?: unknown } | string>;
    const name: Record<string, string> = { pob: "System POB", non_saarc: "System Non-SAARC", saarc: "System SAARC" };
    const parts = Object.entries(c).map(([k, v]) =>
      k === "remarks" && typeof v === "object" ? `remarks: "${v.to}"`
      : k === "verified" ? (v === "removed" ? "verification removed" : `verified (${v})`)
      : k === "system" ? String(v)
      : typeof v === "object" ? `${name[k] ?? k} ${v.from} → ${v.to} (flight log ${v.flight_log})` : `${k}: ${v}`);
    return `CAAB reconciliation ${x.date}: ${parts.join("; ")}`;
  }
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
  const [rows, setRows] = useState<(DayRow | BillFlight | EmbFlight)[]>(() => structuredClone(doc.kind === "P7P8" || doc.kind === "EMB" ? doc.details.flights ?? [] : doc.details.day_rows ?? []));
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const cols: [string, string][] = doc.kind === "EMB"
    ? [["date", "Date"], ["flight", "Flight"], ["pax", "Total pax"], ["infant", "Infant"], ["transit", "Transit"], ["others", "Others"],
       ["fee", "Fee-paying pax"], ["amount", "Amount BDT"]]
    : doc.kind === "P7P8"
    ? [["date", "Date"], ["flight", "Flight"], ["pax_saarc", "Pax SAARC"], ["pax_outside", "Pax outside"], ["infant_saarc", "Infant SAARC"],
       ["infant_outside", "Infant outside"], ["transit_saarc", "Transit SAARC"], ["transit_outside", "Transit outside"],
       ["fee_saarc", "Fee-paying SAARC"], ["fee_outside", "Fee-paying outside"], ["amount", "Amount USD"]]
    : [["day", "Day"], ["flight", "Flight"], ["total", "Total No of Pax"], ["transit", "Transit"], ["chd", "CHD"], ["ar1", "Ar-1 (outside SAARC)"],
       ["ar2", "Ar-2 (SAARC)"], ["ar3", "Ar-3"], ["pax", "Total pax"]];
  const set = (i: number, k: string, v: string) => setRows((r) => r.map((x, j) => j === i ? { ...x, [k]: k === "flight" || k === "date" || k === "amount" ? v : Number(v) } : x));
  const save = async () => {
    setSaving(true); setErr("");
    try {
      const details = doc.kind === "P7P8" || doc.kind === "EMB" ? { ...doc.details, flights: rows } : { ...doc.details, day_rows: rows };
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




/** Switch between this station's invoices (the handling agent's, in Invoice reconciliation) and the CAAB reconciliation. */
function InvoiceSwitch({ stationId, month }: { stationId: string; month: string }) {
  const nav = useNavigate();
  const kinds = useQuery({ queryKey: ["summary-kinds", stationId], queryFn: () => api.get<{ kind: string; label: string; agent: string | null }[]>(`/stations/${stationId}/summary/kinds`),
    retry: false });
  if (!kinds.data) return null;
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return (
    <select aria-label="Invoice" className="btn" style={{ minHeight: 0 }} value="CAAB"
      onChange={(e) => e.target.value !== "CAAB" && nav(`/station/summary?station=${stationId}&kind=${e.target.value}&from=${month}-01&to=${month}-${String(last).padStart(2, "0")}`)}>
      {kinds.data.map((k) => <option key={k.kind} value={k.kind}>{k.label}{k.agent ? ` (${k.agent})` : ""}</option>)}
      <option value="CAAB">CAAB reconciliation (passenger taxes)</option>
    </select>);
}
