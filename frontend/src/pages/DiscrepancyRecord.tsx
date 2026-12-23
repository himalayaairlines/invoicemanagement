import { useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useRef, useState } from "react";
import { api, ApiError, qs, saveBlob } from "../api";
import { Dialog, ErrorState, Loading, useToast } from "../ui";
import { EmailView } from "./RaiseDiscrepancy";

// the stations' control dashboard (globe, alerts, disputes, accruals), with the 3D globe loaded only here
const ControlDashboard = lazy(() => import("./Dashboard"));

/* The admin team's discrepancy record: every discrepancy raised with an airport, handling agent or authority, the
   credit note expected and what came of it, with a dashboard of the amounts raised and recovered per year (in USD at
   the exchange rates kept below). */

type Rec = { id: string; date_raised: string; raised_to: string; station_code: string; discrepancy: string; action_taken: string;
  status: "PENDING" | "DONE"; outcome: string; outcome_label: string; currency: string; expected_amount: string | null;
  expected_text: string; recovered_amount: string | null; credit_note: string; mail_text?: string };
type Bucket = { count: number; raised_usd: string; recovered_usd: string; rejected_usd: string; open_usd: string; open: number;
  recovery_rate: string | null; by_currency: Record<string, string> };
type Dash = { total: Bucket; years: (Bucket & { year: number })[]; parties: (Bucket & { party: string })[];
  stations: (Bucket & { station: string })[]; missing_rates: string[] };
type Data = { year: number | null; records: Rec[]; dashboard: Dash; year_dashboard: Dash | null; years: number[];
  rates: { currency: string; per_usd: string; source: string; updated_at: string }[]; outcomes: Record<string, string>;
  parties: string[]; currencies: string[];
  imported?: { rows: number; added: number; skipped: number; warnings: string[] } };

const usd = (v: string | number) => `USD ${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const amt = (v: string) => Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
const RECOVERED = ["CREDIT_RECEIVED", "SETTLED", "PARTLY"];

export default function DiscrepancyRecord() {
  const [year, setYear] = useState<number | null>(null);
  const key = ["discrepancy-record", year];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<Data>(`/discrepancy-record${qs({ year })}`) });
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState<Rec | "new" | null>(null);
  const [mail, setMail] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Rec | null>(null);
  const [rates, setRates] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [find, setFind] = useState("");
  const [show, setShow] = useState("all");
  const file = useRef<HTMLInputElement>(null);
  const took = (d: Data) => qc.setQueryData(key, d);

  const importFile = async (f?: File) => {
    if (!f) return;
    setBusy(true); setError("");
    const form = new FormData();
    form.append("file", f);
    try {
      const d = await api.upload<Data>(`/discrepancy-record/import${qs({ year })}`, form);
      took(d);
      const i = d.imported!;
      toast(`${f.name}: ${i.added} discrepancy(ies) added${i.skipped ? `, ${i.skipped} already in the record` : ""}.`);
      if (i.warnings.length) setError(`Check in ${f.name}: ${i.warnings.join(" · ")}`);
    } catch (e) { setError(`${f.name}: ${(e as ApiError).message}`); }
    finally { setBusy(false); if (file.current) file.current.value = ""; }
  };

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const dash = d?.year_dashboard ?? d?.dashboard;
  const max = Math.max(1, ...(d?.dashboard.years ?? []).map((y) => Number(y.raised_usd)));
  const term = find.trim().toLowerCase();
  const records = (d?.records ?? []).filter((r) => (show === "all" || (show === "open" ? r.status === "PENDING" : r.outcome === show))
    && (!term || [r.raised_to, r.station_code, r.discrepancy, r.action_taken, r.credit_note, r.expected_text].join(" ").toLowerCase().includes(term)));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Discrepancy record</h1>
          <p className="muted" style={{ margin: 0 }}>Every station at a glance, then the discrepancies raised with airports, handling agents and authorities, the credit note expected and what came of it.</p>
        </div>
        <div className="toolbar">
          <select aria-label="Year" className="btn" style={{ minHeight: 0 }} value={year ?? ""} onChange={(e) => setYear(e.target.value ? Number(e.target.value) : null)}>
            <option value="">All years</option>
            {(d?.years ?? []).map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
          <button className="btn btn-primary" onClick={() => setEditing("new")}>Add discrepancy</button>
          <input ref={file} type="file" accept=".xlsx" hidden onChange={(e) => importFile(e.target.files?.[0])} />
          <button className="btn" disabled={busy} onClick={() => file.current?.click()}>{busy ? "Reading…" : "Import Excel"}</button>
          <button className="btn" onClick={() => saveBlob(`/discrepancy-record/record.xlsx${qs({ year })}`, year ? `Discrepancy_record_${year}.xlsx` : "Discrepancy_record.xlsx")}>Export</button>
          <button className="btn" onClick={() => setRates(true)}>Exchange rates</button>
        </div>
      </div>
      <Suspense fallback={<Loading label="Loading the dashboard" />}><ControlDashboard /></Suspense>
      <h2 className="dr-section">Discrepancies raised</h2>
      {error && <div className="notice notice-bad" role="alert">{error}</div>}
      {!d || !dash ? <Loading label="Loading the record" /> : <>
        {dash.missing_rates.length > 0 && <div className="notice notice-bad">No exchange rate for {dash.missing_rates.join(", ")}: those amounts are left out of the USD totals. Add the rate under Exchange rates.</div>}
        <div className="dr-kpis">
          <div className="dr-kpi"><span>Raised{year ? ` in ${year}` : ", all years"}</span><strong>{usd(dash.total.raised_usd)}</strong>
            <small>{dash.total.count} discrepancy(ies)</small></div>
          <div className="dr-kpi dr-good"><span>Recovered</span><strong>{usd(dash.total.recovered_usd)}</strong>
            <small>{dash.total.recovery_rate ? `${dash.total.recovery_rate}% of the amount raised` : "–"}</small></div>
          <div className="dr-kpi dr-bad"><span>Rejected</span><strong>{usd(dash.total.rejected_usd)}</strong><small>not recovered</small></div>
          <div className="dr-kpi dr-wait"><span>Still open</span><strong>{usd(dash.total.open_usd)}</strong>
            <small>{dash.total.open} waiting for a reply or settlement</small></div>
        </div>

        <div className="dr-grid">
          <section className="panel" aria-label="Discrepancy raised per year">
            <h2 className="panel-title">Discrepancy raised per year</h2>
            <table className="table dr-years">
              <thead><tr><th>Year</th><th className="num">Raised</th><th>Amount raised and recovered (USD)</th><th className="num">Raised</th>
                <th className="num">Recovered</th><th className="num">Rejected</th><th className="num">Open</th></tr></thead>
              <tbody>
                {d.dashboard.years.map((y) => (
                  <tr key={y.year} className={year === y.year ? "dr-on" : ""} onClick={() => setYear(year === y.year ? null : y.year)} style={{ cursor: "pointer" }}>
                    <td><strong>{y.year}</strong></td><td className="num">{y.count}</td>
                    <td><div className="dr-bar" title={`Raised ${usd(y.raised_usd)}, recovered ${usd(y.recovered_usd)}`}>
                      <span className="dr-bar-raised" style={{ width: `${(Number(y.raised_usd) / max) * 100}%` }} />
                      <span className="dr-bar-rec" style={{ width: `${(Number(y.recovered_usd) / max) * 100}%` }} /></div></td>
                    <td className="num">{amt(y.raised_usd)}</td><td className="num">{amt(y.recovered_usd)}</td>
                    <td className="num">{amt(y.rejected_usd)}</td><td className="num">{amt(y.open_usd)}</td>
                  </tr>))}
              </tbody>
              <tfoot><tr><th>Total</th><th className="num">{d.dashboard.total.count}</th><th />
                <th className="num">{amt(d.dashboard.total.raised_usd)}</th><th className="num">{amt(d.dashboard.total.recovered_usd)}</th>
                <th className="num">{amt(d.dashboard.total.rejected_usd)}</th><th className="num">{amt(d.dashboard.total.open_usd)}</th></tr></tfoot>
            </table>
            <p className="muted dr-legend"><span className="dr-key dr-key-raised" /> raised <span className="dr-key dr-key-rec" /> recovered · Click a year to see only its discrepancies.</p>
          </section>
          <section className="panel" aria-label="By party">
            <h2 className="panel-title">{year ? `${year}: r` : "R"}aised with</h2>
            <table className="table">
              <thead><tr><th>Raised to</th><th className="num">No.</th><th className="num">Raised (USD)</th><th className="num">Recovered</th></tr></thead>
              <tbody>{dash.parties.map((p) => <tr key={p.party}><td>{p.party}</td><td className="num">{p.count}</td>
                <td className="num">{amt(p.raised_usd)}</td><td className="num">{amt(p.recovered_usd)}</td></tr>)}</tbody>
            </table>
            <p className="muted" style={{ fontSize: 12 }}>In their own currencies: {Object.entries(dash.total.by_currency).map(([c, v]) => `${c} ${amt(v)}`).join(" · ")}</p>
          </section>
        </div>

        <section className="panel" aria-label="Discrepancies">
          <div className="dr-listhead">
            <h2 className="panel-title" style={{ border: 0, padding: 0, margin: 0 }}>{year ? `${year}: ` : ""}{records.length} discrepancy(ies)</h2>
            <input type="search" placeholder="Search" aria-label="Search the discrepancies" value={find} onChange={(e) => setFind(e.target.value)} />
            <select aria-label="Show" value={show} onChange={(e) => setShow(e.target.value)}>
              <option value="all">All</option><option value="open">Pending</option>
              {Object.entries(d.outcomes).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div style={{ overflowX: "auto" }}>
            <table className="table dr-table">
              <thead><tr><th>Date raised</th><th>Raised to</th><th>Station</th><th>Discrepancy</th><th>Action taken</th><th>Status</th>
                <th className="num">Expected credit note</th><th>Outcome</th><th>Credit note</th><th /></tr></thead>
              <tbody>
                {records.map((r) => (
                  <tr key={r.id}>
                    <td style={{ whiteSpace: "nowrap" }}>{day(r.date_raised)}</td><td>{r.raised_to}</td><td>{r.station_code}</td>
                    <td className="dr-text">{r.discrepancy}</td><td>{r.action_taken}</td>
                    <td><span className={`dr-status ${r.status === "DONE" ? "dr-done" : "dr-pending"}`}>{r.status === "DONE" ? "Done" : "Pending"}</span></td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>{r.expected_amount ? `${r.currency} ${amt(r.expected_amount)}` : r.expected_text || "–"}</td>
                    <td><span className={`dr-out dr-out-${RECOVERED.includes(r.outcome) ? "good" : r.outcome === "REJECTED" ? "bad" : "wait"}`}>{r.outcome_label}</span>
                      {r.recovered_amount && r.recovered_amount !== r.expected_amount && <div className="muted" style={{ fontSize: 12 }}>{r.currency} {amt(r.recovered_amount)} recovered</div>}</td>
                    <td className="dr-text">{r.credit_note}</td>
                    <td style={{ whiteSpace: "nowrap" }}>{r.mail_text && <><button className="btn-link" onClick={() => setMail(r.mail_text!)}>E-mail</button>{" "}</>}
                      <button className="btn-link" onClick={() => setEditing(r)}>Edit</button>{" "}
                      <button className="btn-link" onClick={() => setRemoving(r)}>Delete</button></td>
                  </tr>))}
                {records.length === 0 && <tr><td colSpan={10} className="muted">No discrepancies{year ? ` raised in ${year}` : ""}{term ? ` matching "${find}"` : ""}.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>

        {mail !== null && <EmailView text={mail} onClose={() => setMail(null)} />}
        {editing && <EditRecord rec={editing === "new" ? null : editing} data={d} year={year} onClose={() => setEditing(null)}
          onSaved={(nd, msg) => { took(nd); setEditing(null); toast(msg); }} />}
        {removing && <Dialog title="Delete this discrepancy?" onClose={() => setRemoving(null)}>
          <p>{day(removing.date_raised)}, {removing.raised_to}: {removing.discrepancy}</p>
          <p className="muted">It is removed from the record and the dashboard. The audit trail keeps a copy.</p>
          <div className="actions"><button className="btn" onClick={() => setRemoving(null)}>Cancel</button>
            <button className="btn btn-danger" onClick={async () => {
              try { await api.del(`/discrepancy-record/${removing.id}${qs({ year })}`); await q.refetch(); toast("Deleted."); }
              catch (e) { setError((e as ApiError).message); }
              setRemoving(null);
            }}>Delete</button></div>
        </Dialog>}
        {rates && <Rates data={d} year={year} onClose={() => setRates(false)} onSaved={(nd) => { took(nd); toast("Exchange rate saved."); }} />}
      </>}
    </>
  );
}

function EditRecord({ rec, data, year, onClose, onSaved }: { rec: Rec | null; data: Data; year: number | null; onClose: () => void;
  onSaved: (d: Data, msg: string) => void }) {
  const [f, setF] = useState({
    date_raised: rec?.date_raised ?? new Date().toISOString().slice(0, 10), raised_to: rec?.raised_to ?? "", station_code: rec?.station_code ?? "",
    discrepancy: rec?.discrepancy ?? "", action_taken: rec?.action_taken ?? "", status: rec?.status ?? "PENDING", outcome: rec?.outcome ?? "OPEN",
    currency: rec?.currency ?? "", expected_amount: rec?.expected_amount ?? "", recovered_amount: rec?.recovered_amount ?? "", credit_note: rec?.credit_note ?? "" });
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }));
  const recovered = RECOVERED.includes(f.outcome);
  const save = async () => {
    setSaving(true); setErr("");
    const body = { ...f, expected_amount: f.expected_amount === "" ? null : f.expected_amount,
      recovered_amount: !recovered || f.recovered_amount === "" ? null : f.recovered_amount };
    try {
      const d = rec ? await api.put<Data>(`/discrepancy-record/${rec.id}${qs({ year })}`, body) : await api.post<Data>(`/discrepancy-record${qs({ year })}`, body);
      onSaved(d, rec ? "Saved." : "Discrepancy added.");
    } catch (e) { setErr((e as ApiError).message); } finally { setSaving(false); }
  };
  return (
    <Dialog title={rec ? "Edit discrepancy" : "Add a discrepancy"} onClose={onClose} wide>
      {err && <div className="notice notice-bad" role="alert">{err}</div>}
      <div className="dr-form">
        <label>Date raised<input type="date" value={f.date_raised} onChange={(e) => set("date_raised", e.target.value)} /></label>
        <label>Raised to<input list="dr-parties" value={f.raised_to} onChange={(e) => set("raised_to", e.target.value)} placeholder="e.g. DNATA, NAC, GACA" />
          <datalist id="dr-parties">{data.parties.map((p) => <option key={p} value={p} />)}</datalist></label>
        <label>Station<input value={f.station_code} maxLength={3} onChange={(e) => set("station_code", e.target.value.toUpperCase())} placeholder="worked out if left empty" /></label>
        <label className="dr-wide">Discrepancy<textarea rows={3} value={f.discrepancy} onChange={(e) => set("discrepancy", e.target.value)} /></label>
        <label>Action taken<input value={f.action_taken} onChange={(e) => set("action_taken", e.target.value)} placeholder="e.g. Mailed to DNATA" /></label>
        <label>Status<select value={f.status} onChange={(e) => set("status", e.target.value)}><option value="PENDING">Pending</option><option value="DONE">Done</option></select></label>
        <label>Currency<input list="dr-currencies" value={f.currency} maxLength={3} onChange={(e) => set("currency", e.target.value.toUpperCase())} />
          <datalist id="dr-currencies">{data.currencies.map((c) => <option key={c} value={c} />)}</datalist></label>
        <label>Expected credit note amount<input inputMode="decimal" value={f.expected_amount} onChange={(e) => set("expected_amount", e.target.value)} /></label>
        <label>Outcome<select value={f.outcome} onChange={(e) => set("outcome", e.target.value)}>
          {Object.entries(data.outcomes).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        {recovered && <label>Amount recovered<input inputMode="decimal" value={f.recovered_amount} placeholder={f.expected_amount || ""} onChange={(e) => set("recovered_amount", e.target.value)} /></label>}
        <label className="dr-wide">Credit note (if applicable or issued)<textarea rows={2} value={f.credit_note} onChange={(e) => set("credit_note", e.target.value)} /></label>
      </div>
      <div className="actions"><button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-primary" disabled={saving || !f.raised_to.trim() || !f.discrepancy.trim()} onClick={save}>{saving ? "Saving…" : rec ? "Save" : "Add discrepancy"}</button></div>
    </Dialog>
  );
}

function Rates({ data, year, onClose, onSaved }: { data: Data; year: number | null; onClose: () => void; onSaved: (d: Data) => void }) {
  const [vals, setVals] = useState<Record<string, string>>(Object.fromEntries(data.rates.map((r) => [r.currency, r.per_usd])));
  const [added, setAdded] = useState("");
  const [err, setErr] = useState("");
  const save = async (currency: string) => {
    setErr("");
    try { onSaved(await api.put<Data>(`/discrepancy-record/rates${qs({ year })}`, { currency, per_usd: vals[currency], source: `set by hand ${new Date().toISOString().slice(0, 10)}` })); }
    catch (e) { setErr((e as ApiError).message); }
  };
  return (
    <Dialog title="Exchange rates for the USD totals" onClose={onClose}>
      <p className="muted" style={{ marginTop: 0 }}>How many of each currency make one US dollar. The dashboard converts every amount with these rates.</p>
      {err && <div className="notice notice-bad" role="alert">{err}</div>}
      <table className="table">
        <thead><tr><th>Currency</th><th className="num">Per 1 USD</th><th>Source</th><th /></tr></thead>
        <tbody>
          {data.rates.map((r) => (
            <tr key={r.currency}><td>{r.currency}</td>
              <td className="num"><input className="tc-cell" style={{ width: 100 }} aria-label={`${r.currency} per USD`} value={vals[r.currency] ?? ""}
                disabled={r.currency === "USD"} onChange={(e) => setVals({ ...vals, [r.currency]: e.target.value })} /></td>
              <td className="muted" style={{ fontSize: 12 }}>{r.source}</td>
              <td>{r.currency !== "USD" && vals[r.currency] !== r.per_usd && <button className="btn btn-primary" onClick={() => save(r.currency)}>Save</button>}</td></tr>))}
          <tr><td><input className="tc-cell" style={{ width: 60 }} aria-label="New currency" placeholder="e.g. INR" maxLength={3} value={added}
            onChange={(e) => setAdded(e.target.value.toUpperCase())} /></td>
            <td className="num"><input className="tc-cell" style={{ width: 100 }} aria-label="New currency per USD" value={vals[added] ?? ""}
              onChange={(e) => setVals({ ...vals, [added]: e.target.value })} disabled={added.length !== 3} /></td>
            <td /><td>{added.length === 3 && vals[added] && <button className="btn btn-primary" onClick={() => save(added)}>Add</button>}</td></tr>
        </tbody>
      </table>
      <div className="actions"><button className="btn" onClick={onClose}>Close</button></div>
    </Dialog>
  );
}
