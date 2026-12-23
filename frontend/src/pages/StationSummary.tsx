import MatarPaper, { type MatarPair } from "./MatarPaper";
import DubaiAirportsPaper from "./DubaiAirportsPaper";
import DnataPaper from "./DnataPaper";
import BimanPaper from "./BimanPaper";
import PosPaper from "./PosPaper";
import { DisputeList, NewDispute, type Dispute } from "./Disputes";
import RaiseDiscrepancy from "./RaiseDiscrepancy";
import KliaPaper, { type KliaRow } from "./KliaPaper";
import { DacoPaper, NacPaper, SgsPaper, type BlockPair } from "./MorePapers";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { TRANSIT_SECTORS } from "./StationLog";
import { api, ApiError, money, qs, saveBlob } from "../api";
import { Dialog, ErrorState, Loading, useToast } from "../ui";

/* Station summary (administrators): the flight log of the dates chosen, laid out like the handling agent's invoice
   summary, beside the agent's own invoice uploaded for those dates. Each line shows the difference, flagged, and an
   explanation: the system's reason where it can find one, or the administrator's own words. */

type Side = { qty: string; rate: string; amount: string } | null;
type Line = { key: string; description: string; type: string; system: Side; uploaded: Side;
  difference: { qty: string; amount: string } | null; flag: boolean; reason: string; remarks: string[]; explanation: string | null };
type Pair = { key: string; date: string; flights: string; in_log: string[]; on_invoice: boolean; in_system: boolean; type: string;
  sta: string | null; ata: string | null; std: string | null; atd: string | null; pax_in: number | null; pax_out: number | null;
  serial: string | null; page: number | null; remark: string;
  system_amount: string; uploaded_amount: string | null; flag: boolean;
  items: { description: string; type: string; system_qty: string | null; system_amount: string | null; uploaded_qty: string | null;
    uploaded_amount: string | null; flag: boolean }[] };
type Upload = { id: string; invoice_no: string; file_name: string; period_from: string; period_to: string; uploaded_at: string;
  warnings: string[]; flights: number; grand_total: string | null; forms: boolean; to_confirm: number;
  remarks: string; remarks_by: string; remarks_at: string | null; verified: boolean; verified_by: string; verified_at: string | null };
type FormItem = { description: string; qty: string; rate: string; amount: string };
type Form = { page: number; status: "PREFILLED" | "ENTERED"; serial: string; flight_out: string; reg: string; type: string; std: string | null;
  items: FormItem[]; form_total: string | null; remark: string; has_image: boolean; checks: string[] };
type Summary = { station: { id: string; code: string; name: string }; kind: string; kind_label: string; agent: string | null;
  format: { accept: string; hint: string; standard?: boolean } | null; date_from: string; date_to: string; flights_in_log: number;
  turnarounds_on_invoice: number; forms_to_confirm: number; form_lines: string[] | null; covered: { from: string; to: string } | null; uploads: Upload[]; lines: Line[]; pairs: Pair[]; listing?: KliaRow[]; disputes?: Dispute[]; raise_to?: string; currency?: string; log_days?: { date: string; flight: string }[];
  totals: { system: string; uploaded: string | null; difference: string | null }; differences: number; uses_draft_rates: boolean;
  layout?: string | null; half?: number;
  problems: string[]; warnings: string[]; kinds: { kind: string; label: string; agent: string | null }[];
  uploaded?: { invoice_no: string; period_from: string; period_to: string; flights: number; replaced: boolean } };

const day = (iso: string) => new Date(iso.slice(0, 10) + "T00:00:00").toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
const hm = (iso: string | null) => iso ? iso.slice(11, 16) : "–";
const signed = (v: string | null | undefined) => v == null ? "–" : Number(v) > 0 ? `+${v}` : v;
const signedMoney = (v: string | null | undefined) => v == null ? "–" : Number(v) > 0 ? `+${money(v)}` : money(v);

export default function StationSummary() {
  const [params, setParams] = useSearchParams();
  const stationId = params.get("station") ?? "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const kind = params.get("kind") ?? "GROUND_HANDLING";
  const toast = useToast();
  const qc = useQueryClient();
  const key = ["station-summary", stationId, kind, from, to];
  const query = qs({ kind, date_from: from, date_to: to });
  const base = `/stations/${stationId}/summary`;
  const q = useQuery({ queryKey: key, enabled: !!stationId && !!from && !!to, queryFn: () => api.get<Summary>(base + query) });
  const [tabPick, setTab] = useState<"auto" | "invoice" | "summary" | "flights">("auto");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [only, setOnly] = useState(false);
  const [disputing, setDisputing] = useState<Line | null>(null);
  const [raising, setRaising] = useState<Upload | null>(null);
  const nav = useNavigate();
  const [checking, setChecking] = useState<{ upload: Upload; page: number } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const go = (next: Record<string, string>) => setParams({ station: stationId, from, to, kind, ...next });

  const upload = async (f?: File) => {
    if (!f) return;
    setBusy(true); setError("");
    const form = new FormData();
    form.append("file", f);
    try {
      const data = await api.upload<Summary>(`${base}/upload${query}`, form);
      qc.setQueryData(key, data);
      const u = data.uploaded!;
      if ((u as { forms?: boolean }).forms) {
        toast(`${f.name}: ${u.flights} form(s). Check each one against its page.`);
        const up = data.uploads.find((x) => x.id === (u as { id?: string }).id);
        if (up) setChecking({ upload: up, page: 1 });
        return;
      }
      // Reconciled with the flight log of the invoice's own dates: the page moves to them.
      const moved = u.period_from !== from || u.period_to !== to;
      toast(`${f.name}: invoice ${u.invoice_no || ""} read, ${u.flights} turnaround(s) from ${day(u.period_from)} to ${day(u.period_to)}${u.replaced ? ", replacing the earlier upload" : ""}.`
        + (moved ? " Showing those dates against the flight log." : ""));
      if (moved) go({ from: u.period_from, to: u.period_to });
    } catch (e) { setError(`${f.name}: ${(e as ApiError).message}`); }
    finally { setBusy(false); if (file.current) file.current.value = ""; }
  };
  const remove = async (u: Upload) => {
    setBusy(true); setError("");
    try { await api.del(`${base}/upload/${u.id}${query}`); await q.refetch(); toast(`${u.file_name} removed.`); }
    catch (e) { setError((e as ApiError).message); } finally { setBusy(false); }
  };

  if (!stationId) return <ErrorState error={new Error("Choose a station first.")} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  // A station whose invoice has its own paper layout opens on it.
  const tab = tabPick === "auto" ? (d?.layout ? "invoice" : "summary") : tabPick === "invoice" && !d?.layout ? "summary" : tabPick;
  const lines = (d?.lines ?? []).filter((l) => !only || l.flag);
  const pairs = (d?.pairs ?? []).filter((p) => !only || p.flag);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Invoice reconciliation{d ? ` · ${d.station.code}` : ""}</h1>
          <p className="muted" style={{ margin: 0 }}>
            The flight log of the dates chosen, laid out like {d?.agent ? `${d.agent}'s` : "the handling agent's"} invoice, reconciled with the invoice uploaded.
          </p>
        </div>
        <div className="toolbar">
          {d && (d.kinds.length > 1 || TRANSIT_SECTORS[d.station.code]) && (
            <select aria-label="Invoice" className="btn" style={{ minHeight: 0 }} value={kind} onChange={(e) => e.target.value === "CAAB"
              ? nav(`/station/transit-check?station=${d.station.id}&month=${from.slice(0, 7)}`) : go({ kind: e.target.value })}>
              {d.kinds.map((k) => <option key={k.kind} value={k.kind}>{k.label}{k.agent ? ` (${k.agent})` : ""}</option>)}
              {TRANSIT_SECTORS[d.station.code] && <option value="CAAB">CAAB reconciliation (passenger taxes)</option>}
            </select>)}
          <label className="sr-only" htmlFor="sm-from">From</label>
          <input id="sm-from" type="date" className="fx-date" value={from} onChange={(e) => e.target.value && go({ from: e.target.value })} />
          <span aria-hidden="true">to</span>
          <label className="sr-only" htmlFor="sm-to">To</label>
          <input id="sm-to" type="date" className="fx-date" value={to} onChange={(e) => e.target.value && go({ to: e.target.value })} />
          {from && (() => {
            // Invoices billed by half month (e.g. MATAR: 1-15 and 16-end), or the whole month with both halves together.
            const m = from.slice(0, 7);
            const last = String(new Date(Date.UTC(Number(m.slice(0, 4)), Number(m.slice(5, 7)), 0)).getUTCDate()).padStart(2, "0");
            const h = d?.half ?? 15, hh = String(h).padStart(2, "0"), h1 = String(h + 1).padStart(2, "0");
            const opts: [string, string, string][] = [[`1-${h}`, `${m}-01`, `${m}-${hh}`], [`${h + 1}-${Number(last)}`, `${m}-${h1}`, `${m}-${last}`],
              ["Whole month", `${m}-01`, `${m}-${last}`]];
            return <span className="sm-halves" role="group" aria-label="Period">
              {opts.map(([label, f, t]) => <button key={label} className="btn-link" aria-pressed={from === f && to === t}
                onClick={() => go({ from: f, to: t })}>{label}</button>)}</span>;
          })()}
          <button className="btn" disabled={!d} onClick={() => saveBlob(`${base}/summary.xlsx${query}`, `${d?.station.code}_summary_${from}_${to}.xlsx`)}>Export</button>
          <Link className="btn" to={`/station/flight-log?station=${stationId}`}>Daily flight log</Link>
        </div>
      </div>
      {error && <div className="notice notice-bad" role="alert">{error}</div>}
      {!d ? <Loading label="Working out the summary" /> : <>
        <div className="sm-heads">
          <section className="panel sm-side" aria-label="From the flight log">
            <h2 className="panel-title">From the flight log</h2>
            <p>{d.flights_in_log} flight(s) entered from {day(d.date_from)} to {day(d.date_to)}, priced at the agreement rates.</p>
            <p className="sm-big">{money(d.totals.system)}</p>
            {d.uses_draft_rates && <p className="muted">Some rates are still drafts waiting for approval.</p>}
            {d.problems.length > 0 && <details><summary>{d.problems.length} pricing problem(s)</summary>
              <ul className="tc-warn">{d.problems.map((p) => <li key={p}>{p}</li>)}</ul></details>}
          </section>
          <section className="panel sm-side" aria-label="Uploaded invoice">
            <h2 className="panel-title">Uploaded invoice</h2>
            {d.uploads.length === 0
              ? <p className="muted">No invoice uploaded for these dates. {d.format ? `Upload ${d.format.hint}: it can cover a week, 15 days or a month; only the flights from ${day(d.date_from)} to ${day(d.date_to)} are compared.`
                : `The layout of ${d.station.code}'s ${d.kind_label.toLowerCase()} is not set up yet: send a sample invoice so it can be added.`}</p>
              : <>
                {d.uploads.map((u) => (
                  <div key={u.id} className="tc-doc">
                    <p style={{ margin: 0 }}><strong>{u.invoice_no || u.file_name}</strong>: {day(u.period_from)} to {day(u.period_to)},
                      {" "}{u.flights} turnaround(s){u.grand_total ? `, invoice total ${money(u.grand_total)}` : ""}</p>
                    <p className="muted" style={{ margin: "2px 0 0" }}>{u.file_name}</p>
                    {u.forms && <p className={u.to_confirm ? "tc-bad" : "muted"} style={{ margin: "4px 0 0" }}>
                      {u.to_confirm ? `${u.to_confirm} of ${u.flights} form(s) to check: they are not counted until checked.` : `All ${u.flights} forms checked.`}</p>}
                    {u.warnings.length > 0 && <ul className="tc-warn">{u.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
                    {u.verified && <p className="sm-verified" style={{ margin: "4px 0 0" }}>✓ Verified by {u.verified_by}</p>}
                    <div className="actions" style={{ justifyContent: "flex-start", marginTop: 6 }}>
                      {u.forms && <button className="btn" onClick={() => setChecking({ upload: u, page: 1 })}>Check forms</button>}
                      <button className="btn btn-danger" disabled={busy || u.verified} title={u.verified ? "Verified: undo Verified to remove it" : undefined} onClick={() => remove(u)}>Remove</button>
                    </div>
                  </div>))}
                <p>{d.turnarounds_on_invoice} turnaround(s) in the dates chosen.</p>
                <p className="sm-big">{money(d.totals.uploaded)}</p>
              </>}
            {d.format && <>
              <input ref={file} type="file" accept={d.format.accept} hidden onChange={(e) => upload(e.target.files?.[0])} />
              <div className="actions" style={{ justifyContent: "flex-start", marginTop: 6 }}>
                <button className="btn btn-primary" disabled={busy} onClick={() => file.current?.click()}>{busy ? "Reading…" : "Upload invoice"}</button>
                {d.format.standard && <button className="btn-link" onClick={() => saveBlob(`${base}/template.xlsx${query}`,
                  `${d.station.code}_${d.kind.toLowerCase()}_invoice_template.xlsx`)}>Download template</button>}
              </div>
              {d.format.standard && <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>
                Each service line is matched to {d.station.code}'s agreement and reconciled with the flight log: a line that differs is flagged below.</p>}
            </>}
          </section>
        </div>
        {d.uploads.length > 0 && (
          <div className={`notice ${d.differences ? "notice-bad" : "notice-good"}`} role="status" data-testid="sm-status">
            {d.differences ? `${d.differences} line(s) differ: uploaded ${money(d.totals.uploaded)} against ${money(d.totals.system)} from the flight log (difference ${signedMoney(d.totals.difference)}).`
              : `The uploaded invoice matches the flight log from ${day(d.date_from)} to ${day(d.date_to)}.`}
            {d.covered && (d.covered.from > d.date_from || d.covered.to < d.date_to) &&
              ` The uploaded invoice(s) cover ${day(d.covered.from)} to ${day(d.covered.to)} only: flights outside that are shown from the flight log only.`}
          </div>)}
        {d.forms_to_confirm > 0 && <div className="notice notice-info" role="status">{d.forms_to_confirm} form(s) in these dates are not checked yet and are not counted.
          Open <strong>Check forms</strong> to compare each with its page.</div>}
        {checking && <CheckForms upload={checking.upload} start={checking.page} base={base} query={query} lines={d.form_lines ?? []}
          onClose={() => setChecking(null)} onSaved={(data) => qc.setQueryData(key, data)} />}
        {d.warnings.length > 0 && <ul className="tc-warn">{d.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}

        <div className="tabs" role="tablist" aria-label="Summary views" style={{ alignItems: "center" }}>
          {d.layout && <button role="tab" aria-selected={tab === "invoice"} onClick={() => setTab("invoice")}>As on {d.agent}{d.agent?.endsWith("s") ? "'" : "'s"} invoice</button>}
          <button role="tab" aria-selected={tab === "summary"} onClick={() => setTab("summary")}>Summary</button>
          <button role="tab" aria-selected={tab === "flights"} onClick={() => setTab("flights")}>By turnaround</button>
          <label style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Differences only</label>
        </div>

        {tab === "invoice" && d.layout === "matar" ? (
          <MatarPaper uploads={d.uploads} pairs={(d.pairs as unknown as MatarPair[]).filter((p) => !only || p.flag)}
            from={d.date_from} to={d.date_to} />
        ) : tab === "invoice" && d.layout === "dxba" ? (
          <DubaiAirportsPaper uploads={d.uploads as unknown as Parameters<typeof DubaiAirportsPaper>[0]["uploads"]}
            pairs={(d.pairs as unknown as Parameters<typeof DubaiAirportsPaper>[0]["pairs"]).filter((p) => !only || p.flag)}
            from={d.date_from} to={d.date_to} />
        ) : tab === "invoice" && d.layout === "dnata" ? (
          <DnataPaper uploads={d.uploads} pairs={(d.pairs as unknown as Parameters<typeof DnataPaper>[0]["pairs"]).filter((p) => !only || p.flag)}
            lines={d.lines.filter((l) => !only || l.flag)} from={d.date_from} to={d.date_to} />
        ) : tab === "invoice" && d.layout === "biman" ? (
          <BimanPaper uploads={d.uploads} pairs={(d.pairs as unknown as Parameters<typeof BimanPaper>[0]["pairs"]).filter((p) => !only || p.flag)}
            from={d.date_from} to={d.date_to} />
        ) : tab === "invoice" && d.layout === "pos" ? (
          <PosPaper uploads={d.uploads as unknown as Parameters<typeof PosPaper>[0]["uploads"]}
            pairs={(d.pairs as unknown as Parameters<typeof PosPaper>[0]["pairs"]).filter((p) => !only || p.flag)} from={d.date_from} to={d.date_to} />
        ) : tab === "invoice" && d.layout === "daco" ? (
          <DacoPaper uploads={d.uploads as unknown as Parameters<typeof DacoPaper>[0]["uploads"]} pairs={d.pairs as unknown as BlockPair[]} logDays={d.log_days ?? []} />
        ) : tab === "invoice" && d.layout === "sgs" ? (
          <SgsPaper uploads={d.uploads as unknown as Parameters<typeof SgsPaper>[0]["uploads"]} pairs={d.pairs as unknown as BlockPair[]} />
        ) : tab === "invoice" && d.layout === "nac" ? (
          <NacPaper uploads={d.uploads as unknown as Parameters<typeof NacPaper>[0]["uploads"]} pairs={d.pairs as unknown as BlockPair[]} />
        ) : tab === "invoice" && d.layout === "klia" ? (
          <KliaPaper rows={(d.listing ?? []).filter((r) => !only || r.flag)} />
        ) : tab === "summary" ? (
          <section className="panel" aria-label="Summary">
            <div style={{ overflowX: "auto" }}>
              <table className="table sm-table">
                <thead>
                  <tr><th rowSpan={2}>Description</th><th rowSpan={2}>A/C type</th>
                    <th colSpan={3} className="sm-group">From the flight log</th><th colSpan={3} className="sm-group">Uploaded</th>
                    <th colSpan={2} className="sm-group">Difference</th><th rowSpan={2}>Explanation</th></tr>
                  <tr><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th>
                    <th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount</th>
                    <th className="num">Qty</th><th className="num">Amount</th></tr>
                </thead>
                <tbody>
                  {lines.map((l) => (
                    <tr key={l.key} className={l.flag ? "sm-flag" : ""} data-testid="sm-line">
                      <td>{l.flag && <span className="sm-mark" title="Difference">!</span>}{l.description}</td><td>{l.type}</td>
                      <td className="num">{l.system?.qty ?? "–"}</td><td className="num">{l.system?.rate ? l.system.rate.split("/").map(money).join(" / ") : "–"}</td>
                      <td className="num">{l.system ? money(l.system.amount) : "–"}</td>
                      <td className="num">{l.uploaded?.qty ?? "–"}</td><td className="num">{l.uploaded?.rate ? l.uploaded.rate.split("/").map(money).join(" / ") : "–"}</td>
                      <td className="num">{l.uploaded ? money(l.uploaded.amount) : "–"}</td>
                      <td className="num sm-diff">{signed(l.difference?.qty)}</td><td className="num sm-diff">{signedMoney(l.difference?.amount)}</td>
                      <td className="sm-expl">{l.flag || l.explanation ? <Explain line={l} base={base} kind={kind} from={from} to={to}
                        onSaved={(data) => { qc.setQueryData(key, data); toast("Explanation saved."); }} /> : null}
                        {l.flag && d.uploads.length > 0 && <button className="btn-link sm-dispute" onClick={() => setDisputing(l)}>Dispute with the agent</button>}
                        {l.remarks.length > 0 && <details><summary className="muted">Invoice remarks ({l.remarks.length})</summary>
                          <ul className="sm-remarks">{l.remarks.map((r) => <li key={r}>{r}</li>)}</ul></details>}</td>
                    </tr>))}
                  {lines.length === 0 && <tr><td colSpan={11} className="muted">{only ? "No differences." : "Nothing entered or uploaded for these dates."}</td></tr>}
                </tbody>
                <tfoot><tr><th colSpan={4}>Total</th><th className="num">{money(d.totals.system)}</th><th colSpan={2} />
                  <th className="num">{d.totals.uploaded == null ? "–" : money(d.totals.uploaded)}</th><th />
                  <th className="num sm-diff">{signedMoney(d.totals.difference)}</th><th /></tr></tfoot>
              </table>
            </div>
          </section>
        ) : (
          <section className="panel" aria-label="By turnaround">
            <div style={{ overflowX: "auto" }}>
              <table className="table sm-table">
                <thead><tr><th>Date</th><th>Flights</th><th>Type</th><th>STA / ATA</th><th>STD / ATD</th><th>Pax in / out</th>
                  <th>In the flight log</th><th className="num">Flight log</th><th className="num">Uploaded</th><th className="num">Difference</th></tr></thead>
                <tbody>
                  {pairs.map((p) => (
                    <Fragment key={p.key}>
                      <tr className={p.flag ? "sm-flag" : ""}>
                        <td>{day(p.date)}</td><td>{p.flights}{p.serial ? <span className="muted"> · form {p.serial}</span> : null}
                          {p.remark && <div className="muted" style={{ fontSize: 12, maxWidth: 260 }}>{p.remark}</div>}</td><td>{p.type}</td><td>{hm(p.sta)} / {hm(p.ata)}</td><td>{hm(p.std)} / {hm(p.atd)}</td>
                        <td>{p.pax_in ?? "–"} / {p.pax_out ?? "–"}</td>
                        <td>{p.in_log.length ? p.in_log.join(", ") : <span className="tc-bad">Not in the flight log</span>}</td>
                        <td className="num">{money(p.system_amount)}</td>
                        <td className="num">{p.uploaded_amount == null ? <span className="tc-bad">Not on the invoice</span> : money(p.uploaded_amount)}</td>
                        <td className="num sm-diff">{p.uploaded_amount == null ? "–" : signedMoney((Number(p.uploaded_amount) - Number(p.system_amount)).toFixed(2))}</td>
                      </tr>
                      {p.flag && p.items.filter((i) => i.flag).map((i) => (
                        <tr key={p.key + i.description + i.type} className="sm-item">
                          <td /><td colSpan={5} className="muted">{i.description}{i.type ? ` (${i.type})` : ""}</td>
                          <td className="muted">flight log {i.system_qty ?? 0}, invoice {i.uploaded_qty ?? 0}</td>
                          <td className="num muted">{i.system_amount == null ? "–" : money(i.system_amount)}</td>
                          <td className="num muted">{i.uploaded_amount == null ? "–" : money(i.uploaded_amount)}</td>
                          <td className="num sm-diff">{signedMoney((Number(i.uploaded_amount ?? 0) - Number(i.system_amount ?? 0)).toFixed(2))}</td>
                        </tr>))}
                    </Fragment>))}
                  {pairs.length === 0 && <tr><td colSpan={10} className="muted">{only ? "No differences." : "No flights for these dates."}</td></tr>}
                </tbody>
              </table>
            </div>
          </section>
        )}
        {disputing && <NewDispute uploads={d.uploads} line={`${disputing.description}${disputing.type ? ` (${disputing.type})` : ""}`}
          amount={Number(disputing.difference?.amount ?? 0) > 0 ? Number(disputing.difference!.amount).toFixed(2) : ""}
          reason={disputing.explanation || disputing.reason || ""} onClose={() => setDisputing(null)} onDone={() => q.refetch()} />}
        {raising && <RaiseDiscrepancy upload={raising} lines={d.lines.filter((l) => l.flag)} station={d.station.code}
          raiseTo={d.raise_to ?? d.agent ?? ""} currency={d.currency ?? ""} path={`${base}/upload/${raising.id}/raise${query}`}
          onClose={() => setRaising(null)} onDone={() => q.refetch()} />}
        {(d.disputes ?? []).length > 0 && (
          <section className="panel sm-side sm-verify" aria-label="Disputes">
            <h2 className="panel-title">Disputes with the agent</h2>
            <DisputeList rows={d.disputes ?? []} onChanged={() => q.refetch()} />
          </section>)}
        {d.uploads.length > 0 && (
          <section className="panel sm-side sm-verify" aria-label="Invoice verification">
            <h2 className="panel-title">Verification</h2>
            {d.uploads.map((u) => (
              <div key={u.id}>
                {d.uploads.length > 1 && <p style={{ margin: "6px 0 0" }}><strong>{u.invoice_no || u.file_name}</strong></p>}
                <UploadReview key={`${u.id}${u.remarks}${u.verified}`} u={u} onRaise={() => setRaising(u)}
                  save={(body) => api.put<Summary>(`${base}/upload/${u.id}/review${query}`, body).then(() => q.refetch()).then(() => undefined)} />
              </div>))}
          </section>)}
      </>}
    </>
  );
}

/** The explanation box of a line: the system's reason until the administrator writes their own. */
function Explain({ line, base, kind, from, to, onSaved }: { line: Line; base: string; kind: string; from: string; to: string;
  onSaved: (d: Summary) => void }) {
  const [text, setText] = useState(line.explanation ?? line.reason);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => setText(line.explanation ?? line.reason), [line.explanation, line.reason]);
  const changed = text.trim() !== (line.explanation ?? line.reason).trim();
  const save = async (value: string) => {
    setSaving(true); setErr("");
    try { onSaved(await api.put<Summary>(`${base}/note`, { kind, line_key: line.key, date_from: from, date_to: to, text: value })); }
    catch (e) { setErr((e as ApiError).message); } finally { setSaving(false); }
  };
  return (
    <div className="sm-explain">
      <textarea aria-label={`Explanation for ${line.description} ${line.type}`} rows={3} maxLength={2000} value={text}
        placeholder={line.reason ? "" : "No reason found: type why it differs"} onChange={(e) => setText(e.target.value)} />
      <div className="sm-explain-foot">
        <span className="muted">{line.explanation != null ? "Typed" : line.reason ? "Found by the system" : ""}</span>
        {changed && <button className="btn btn-primary" disabled={saving} onClick={() => save(text)}>{saving ? "Saving…" : "Save"}</button>}
        {line.explanation != null && !changed && line.reason && <button className="btn-link" disabled={saving} onClick={() => save("")}>Use the system's reason</button>}
      </div>
      {err && <p className="tc-bad" role="alert">{err}</p>}
    </div>
  );
}


/** Scanned handwritten forms (Dhaka, Biman): each page beside its lines, to check and save. */
function CheckForms({ upload, start, base, query, lines, onClose, onSaved }: { upload: Upload; start: number; base: string; query: string;
  lines: string[]; onClose: () => void; onSaved: (d: Summary) => void }) {
  const q = useQuery({ queryKey: ["summary-upload", upload.id], queryFn: () => api.get<{ forms: Form[]; lines: string[] }>(`${base}/upload/${upload.id}`) });
  const [page, setPage] = useState(start);
  const [draft, setDraft] = useState<{ date: string; flight: string; serial: string; reg: string; form_total: string; remark: string; items: FormItem[] } | null>(null);
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [zoom, setZoom] = useState(false);
  const forms = q.data?.forms ?? [];
  const form = forms.find((f) => f.page === page);
  useEffect(() => {
    if (!form) return;
    setErr("");
    setDraft({ date: (form.std ?? "").slice(0, 10), flight: form.flight_out, serial: form.serial, reg: form.reg, form_total: form.form_total ?? "",
      remark: form.remark, items: form.items.map((i) => ({ ...i })) });
  }, [form]);
  const names = q.data?.lines.length ? q.data.lines : lines;
  const total = (draft?.items ?? []).reduce((t, i) => t + (Number(i.amount) || 0), 0);
  const setItem = (n: number, k: keyof FormItem, v: string) => setDraft((d) => {
    if (!d) return d;
    const items = d.items.map((it, j) => {
      if (j !== n) return it;
      const next = { ...it, [k]: v };
      if (k === "qty" || k === "rate") next.amount = ((Number(next.qty) || 0) * (Number(next.rate) || 0)).toFixed(2);
      return next;
    });
    return { ...d, items };
  });
  const save = async (andNext: boolean) => {
    if (!draft) return;
    setSaving(true); setErr("");
    try {
      const data = await api.put<Summary>(`${base}/upload/${upload.id}/form/${page}${query}`, {
        date: draft.date, flight: draft.flight, serial: draft.serial, reg: draft.reg, form_total: draft.form_total || null, remark: draft.remark,
        items: draft.items.filter((i) => i.description && (Number(i.qty) || Number(i.amount))) });
      onSaved(data);
      await q.refetch();
      if (andNext && page < forms.length) setPage(page + 1);
    } catch (e) { setErr((e as ApiError).message); } finally { setSaving(false); }
  };
  const off = draft && draft.form_total !== "" && Math.abs(total - Number(draft.form_total)) > 0.005;
  return (
    <Dialog title={`${upload.file_name}: form ${page} of ${forms.length || upload.flights}`} onClose={onClose} wide>
      {!form || !draft ? <Loading label="Opening the forms" /> : <div className="sm-forms">
        <div className="sm-page">
          <img src={`/api${base}/upload/${upload.id}/page/${page}.jpg`} alt={`Page ${page} of the scanned forms`}
            className={zoom ? "sm-zoom" : ""} onClick={() => setZoom(!zoom)} title={zoom ? "Click to fit" : "Click to enlarge"} />
        </div>
        <div className="sm-entry">
          <p className={form.status === "ENTERED" ? "muted" : "tc-bad"} style={{ marginTop: 0 }}>
            {form.status === "ENTERED" ? "Checked and counted." : "Filled in from the flight log: compare with the page, correct what differs and save."}</p>
          {err && <div className="notice notice-bad" role="alert">{err}</div>}
          <div className="sm-fields">
            <label>Date<input type="date" value={draft.date} onChange={(e) => setDraft({ ...draft, date: e.target.value })} /></label>
            <label>Flight<input value={draft.flight} onChange={(e) => setDraft({ ...draft, flight: e.target.value })} /></label>
            <label>Serial no<input value={draft.serial} onChange={(e) => setDraft({ ...draft, serial: e.target.value })} /></label>
            <label>Reg<input value={draft.reg} onChange={(e) => setDraft({ ...draft, reg: e.target.value })} /></label>
          </div>
          <table className="table tc-lines">
            <thead><tr><th>Type of service</th><th className="num">Qty</th><th className="num">Rate</th><th className="num">Amount (USD)</th><th /></tr></thead>
            <tbody>
              {draft.items.map((it, n) => (
                <tr key={n}>
                  <td><select aria-label={`Service ${n + 1}`} value={it.description} onChange={(e) => setItem(n, "description", e.target.value)}>
                    {[...new Set([...names, it.description])].map((x) => <option key={x} value={x}>{x}</option>)}</select></td>
                  <td><input className="tc-cell" aria-label={`Quantity ${n + 1}`} value={it.qty} inputMode="decimal" onChange={(e) => setItem(n, "qty", e.target.value)} /></td>
                  <td><input className="tc-cell" aria-label={`Rate ${n + 1}`} value={it.rate} inputMode="decimal" onChange={(e) => setItem(n, "rate", e.target.value)} /></td>
                  <td><input className="tc-cell" aria-label={`Amount ${n + 1}`} value={it.amount} inputMode="decimal" onChange={(e) => setItem(n, "amount", e.target.value)} /></td>
                  <td><button className="btn-link" aria-label={`Remove line ${n + 1}`} onClick={() => setDraft({ ...draft, items: draft.items.filter((_, j) => j !== n) })}>Remove</button></td>
                </tr>))}
            </tbody>
            <tfoot>
              <tr><td colSpan={5}><button className="btn-link" onClick={() => setDraft({ ...draft, items: [...draft.items, { description: names[0] ?? "", qty: "1", rate: "0", amount: "0.00" }] })}>Add a line</button></td></tr>
              <tr><th colSpan={3}>Lines add up to</th><th className="num">{total.toFixed(2)}</th><th /></tr>
              <tr><th colSpan={3}>Total written on the form</th>
                <th className="num"><input className="tc-cell" aria-label="Total written on the form" value={draft.form_total} inputMode="decimal"
                  onChange={(e) => setDraft({ ...draft, form_total: e.target.value })} /></th><th /></tr>
            </tfoot>
          </table>
          {off && <p className="tc-bad" role="alert">The lines add up to {total.toFixed(2)}, not the {Number(draft.form_total).toFixed(2)} written on the form.</p>}
          <label className="field">Remark<input value={draft.remark} maxLength={500} onChange={(e) => setDraft({ ...draft, remark: e.target.value })}
            placeholder="e.g. total corrected by hand on the form" /></label>
          <div className="actions">
            <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
            <button className="btn" disabled={page >= forms.length} onClick={() => setPage(page + 1)}>Next</button>
            <button className="btn btn-primary" disabled={saving || !draft.date || !draft.flight} onClick={() => save(true)}>
              {saving ? "Saving…" : page < forms.length ? "Save and next" : "Save"}</button>
          </div>
          <p className="muted" style={{ fontSize: 12 }}>{forms.filter((f) => f.status === "PREFILLED").length} form(s) still to check.</p>
        </div>
      </div>}
    </Dialog>
  );
}

const QUICK = ["Discrepancy: raised with the agent", "Waiting for email confirmation", "Waiting for a revised invoice", "Checked, no discrepancy"];

/** The verification staff's check of an uploaded invoice: remarks and Verified. */
function UploadReview({ u, save, onRaise }: { u: Upload; save: (b: { remarks: string; verified: boolean }) => Promise<void>; onRaise: () => void }) {
  const [text, setText] = useState(u.remarks);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
  const run = async (verified: boolean, remarks = text) => {
    setBusy(true); setErr("");
    try { await save({ remarks, verified }); } catch (e) { setErr((e as ApiError).message); } finally { setBusy(false); }
  };
  const changed = text.trim() !== u.remarks;
  return (
    <div className={`sm-review${u.verified ? " is-verified" : ""}`}>
      <label className="sm-review-label" htmlFor={`rm-${u.id}`}>Remarks <span className="muted" style={{ fontWeight: 400 }}>(optional)</span></label>
      <textarea id={`rm-${u.id}`} rows={2} value={text} disabled={busy} maxLength={2000}
        placeholder="A discrepancy, waiting for email confirmation, a message for the team…" onChange={(e) => setText(e.target.value)} />
      <div className="sm-quick">{QUICK.map((qk) => <button key={qk} type="button" className="btn-link" disabled={busy}
        onClick={() => setText(text.trim() ? `${text.trim()}. ${qk}` : qk)}>{qk}</button>)}</div>
      {u.remarks && !changed && <p className="muted" style={{ margin: "2px 0 0" }}>Remarks by {u.remarks_by}, {when(u.remarks_at)}</p>}
      {err && <p className="tc-bad" style={{ margin: "4px 0 0" }}>{err}</p>}
      <div className="actions" style={{ justifyContent: "flex-start", marginTop: 6 }}>
        <button className="btn" disabled={busy || !changed} onClick={() => run(u.verified)}>Save remarks</button>
        {u.verified
          ? <><span className="sm-verified">✓ Verified by {u.verified_by}, {when(u.verified_at)}</span>
            <button className="btn-link" disabled={busy} onClick={() => run(false)}>Undo verified</button></>
          : <button className="btn btn-ok" disabled={busy} title="The invoice is checked"
              onClick={() => run(true)}>Verified</button>}
        <button className="btn btn-raise" disabled={busy} onClick={onRaise}>Raise discrepancy</button>
      </div>
    </div>);
}
