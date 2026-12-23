import { Fragment, useRef, useState, type ReactNode } from "react";

/* Dhaka: CAAB's four monthly documents, each in its own box, and the one chosen laid out as CAAB sends it:
   the embarkation bill and the airport development & security fee bill (page 1 and the flight page), and the OW and
   FATT sheets. In each figure: CAAB's, H9's under it, and the difference in red when they differ. */

export type Cell = { caab: number | string | null; h9: number | string | null; diff: number | string | null };
type Late = { within: string; pct: string; amount: string; printed: boolean };
type Bill = { period_from: string; period_to: string; submission_date: string; due_date: string; late: Late[] };
export type DocView = { kind: "EMB" | "P7P8" | "OW" | "FATT"; title: string; currency: string; invoice_no: string; file_name: string; h9_source: string[];
  rate?: string; bill?: Bill | null; summary?: ({ label: string } & Cell)[]; columns?: [string, string][]; groups?: [string, string][];
  summary_pairs?: { label: string; saarc: Cell; outside: Cell }[];
  fees?: { label: string; rate_saarc: string; rate_outside: string; amount: Cell; vat: Cell }[];
  rows: ({ date: string; flight: string; sl?: number; on_bill?: boolean; in_h9?: boolean; check?: string } & Record<string, Cell | string | number | boolean | undefined>)[];
  total?: Record<string, Cell>; areas?: { label: string; rate: string; pax: Cell; amount: Cell }[]; grand_total?: Cell };
type Doc = { kind: string; file_name: string; invoice_no: string; uploaded_at: string; rows: number; warnings: string[]; to_check: number };

const SLOTS: { kind: DocView["kind"]; title: string; sub: string }[] = [
  { kind: "EMB", title: "Bill for Embarkation", sub: "EMB: embarkation fee (BD) and VAT, BDT" },
  { kind: "P7P8", title: "Bill for Airport Development Fee & Security Fee", sub: "ADS: P7 and P8 and VAT, US$" },
  { kind: "OW", title: "Calculation of Excise Duty Tax (OW Tax)", sub: "OW sheet, BDT" },
  { kind: "FATT", title: "Calculation of Foreign Air Travel Tax (FATT)", sub: "UT / FATT sheet, BDT" },
];

const differs = (c?: Cell | null) => !!c && c.diff !== null && c.diff !== undefined && Number(c.diff) !== 0;
const cellsOf = (r: Record<string, unknown>) => Object.values(r).filter((x): x is Cell => !!x && typeof x === "object" && "caab" in (x as object));
function diffCount(v: DocView): number {
  return v.rows.filter((r) => cellsOf(r).some(differs) || r.on_bill === false || ((v.kind === "EMB" || v.kind === "P7P8") && r.in_h9 === false)).length;
}
const fmt = (x: number | string | null | undefined, money?: boolean) => x === null || x === undefined ? "–"
  : money ? Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : Number(x).toLocaleString("en-US");
const sgn = (x: number | string | null, money?: boolean) => x === null ? "" : Number(x) > 0 ? `+${fmt(x, money)}` : fmt(x, money);
const stamp = (iso: string) => new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
const paperDate = (iso: string, short = false) => {
  // As CAAB prints it: 16-Sep-2026 on the bills, 16-Sep-26 on the sheets.
  const [y, mo, day] = iso.split("-").map(Number);
  const m = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][mo - 1];
  return short ? `${day}-${m}-${String(y).slice(2)}` : `${String(day).padStart(2, "0")}-${m}-${y}`;
};
const flightNo = (f: string, dash: boolean) => f.replace(/^H9-?\s?/, dash ? "H9-" : "H9 ");

/** A figure as CAAB has it, H9's under it, and the difference when they differ. A day with nothing on either side shows one 0. */
function Fig({ c, money, className = "" }: { c?: Cell; money?: boolean; className?: string }) {
  if (!c) return <td className={className} />;
  const off = differs(c);
  const quiet = !off && !Number(c.caab) && !Number(c.h9);
  return (
    <td className={`num pp-fig${off ? " pp-off" : ""} ${className}`}>
      <span className="pp-caab">{fmt(c.caab, money)}</span>
      {!quiet && <span className="pp-h9">{fmt(c.h9, money)}</span>}
      {off && <span className="pp-diff">{sgn(c.diff, money)}</span>}
    </td>);
}
const add = (a: Cell, b: Cell): Cell => {
  const caab = Number(a.caab ?? 0) + Number(b.caab ?? 0), h9 = Number(a.h9 ?? 0) + Number(b.h9 ?? 0);
  return { caab: caab.toFixed(2), h9: h9.toFixed(2), diff: (caab - h9).toFixed(2) };
};

/* Taka in words, the way the sheets write it (lakh and crore). */
const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen",
  "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];
function below1000(n: number): string {
  const h = Math.floor(n / 100), r = n % 100;
  const rest = r < 20 ? ONES[r] : `${TENS[Math.floor(r / 10)]}${r % 10 ? " " + ONES[r % 10] : ""}`;
  return [h ? `${ONES[h]} Hundred` : "", rest].filter(Boolean).join(" ");
}
export function takaInWords(amount: number): string {
  let n = Math.round(amount);
  if (n === 0) return "Zero Only.";
  const parts: string[] = [];
  const crore = Math.floor(n / 10_000_000); n %= 10_000_000;
  const lac = Math.floor(n / 100_000); n %= 100_000;
  const th = Math.floor(n / 1000); n %= 1000;
  if (crore) parts.push(`${below1000(crore)} Crore`);
  if (lac) parts.push(`${below1000(lac)} Lac`);
  if (th) parts.push(`${below1000(th)} Thousand`);
  if (n) parts.push(below1000(n));
  return `${parts.join(" ")} Only.`;
}

export default function CaabPapers({ month, monthName, docs, views, canImport, busy, slotBusy, onImport, onRemove, onCheck, other }: {
  month: string; monthName: string; docs: Doc[]; views: DocView[]; canImport: boolean; busy: boolean; slotBusy: string;
  onImport: (kind: string, file: File) => void; onRemove: (kind: string) => void; onCheck: (doc: Doc) => void; other: ReactNode;
}) {
  const files = useRef<Record<string, HTMLInputElement | null>>({});
  const imported = SLOTS.filter((s) => views.some((v) => v.kind === s.kind));
  const [chosen, setChosen] = useState<string>("");
  const show = views.find((v) => v.kind === chosen) ?? views.find((v) => v.kind === imported[0]?.kind);

  return (
    <section className="panel pp-panel" aria-labelledby="pp-title">
      <h2 id="pp-title" className="panel-title">CAAB tax invoice</h2>
      <p className="muted" style={{ margin: "0 16px 10px" }}>CAAB's four documents for {monthName}. Import each PDF in its own box (scans are read);
        it is shown below as CAAB sends it, with H9's figure under each of CAAB's and the difference in red.</p>
      <div className="pp-slots">
        {SLOTS.map((s) => {
          const doc = docs.find((x) => x.kind === s.kind);
          const v = views.find((x) => x.kind === s.kind);
          const n = v ? diffCount(v) : 0;
          return (
            <div key={s.kind} className={`pp-slot${show?.kind === s.kind ? " pp-slot-on" : ""}${doc ? "" : " pp-slot-empty"}`} data-testid={`pp-slot-${s.kind}`}>
              <button type="button" className="pp-slot-head" disabled={!v} onClick={() => setChosen(s.kind)} aria-pressed={show?.kind === s.kind}>
                <strong>{s.title}</strong><span>{s.sub}</span>
              </button>
              {doc ? <>
                <p className="pp-slot-file">{doc.invoice_no ? `Bill No ${doc.invoice_no}. ` : ""}{doc.file_name}, imported {stamp(doc.uploaded_at)}</p>
                <p className={n ? "pp-slot-bad" : "pp-slot-ok"}>{n ? `${n} row(s) differ from H9` : "Agrees with H9"}
                  {doc.to_check ? `; ${doc.to_check} line(s) to check` : ""}</p>
                {doc.warnings.length ? <ul className="tc-warn">{doc.warnings.map((w) => <li key={w}>{w}</li>)}</ul> : null}
              </> : <p className="muted pp-slot-file">Not imported for {monthName} yet.</p>}
              <div className="pp-slot-actions">
                {v && <button className="btn" onClick={() => setChosen(s.kind)}>View</button>}
                {doc && <button className="btn" onClick={() => onCheck(doc)}>{canImport ? "Check lines" : "Lines read"}</button>}
                {canImport && <>
                  <input ref={(el) => { files.current[s.kind] = el; }} type="file" accept=".pdf,.xlsx" hidden
                    onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onImport(s.kind, f); }} />
                  <button className={doc ? "btn" : "btn btn-primary"} disabled={busy} onClick={() => files.current[s.kind]?.click()}>
                    {slotBusy === s.kind ? "Reading…" : doc ? "Import again" : "Import PDF"}</button>
                  {doc && <button className="btn btn-danger" disabled={busy} onClick={() => onRemove(s.kind)}>Remove</button>}
                </>}
              </div>
            </div>);
        })}
      </div>
      <div style={{ margin: "0 16px" }}>{other}</div>
      {show ? <Paper v={show} month={month} monthName={monthName} /> : (
        <p className="muted" style={{ margin: "12px 16px 16px" }}>Import a CAAB document above to see it here as CAAB sends it.</p>)}
    </section>
  );
}

function Legend({ v }: { v: DocView }) {
  return <p className="pp-legend">In each box: <span className="pp-caab">CAAB's figure</span>, under it <span className="pp-h9">H9's</span>
    {" "}(from the {v.h9_source.join(" and ") || "H9 detail"}), and <span className="pp-diff">the difference</span> in red when they differ.</p>;
}

function CaabHead() {
  return <div className="pp-caab-head"><div className="pp-org">Civil Aviation Authority of Bangladesh</div>
    <div>Hazrat Shahjalal International Airport</div><div>Kurmitola, Dhaka, Bangladesh</div></div>;
}

function BillTop({ v, title }: { v: DocView; title: string }) {
  const b = v.bill;
  return <>
    <CaabHead />
    <div className="pp-to">
      <div><strong>To:</strong> HIMALAYA AIRLINES</div>
      <table className="pp-meta"><tbody>
        <tr><th>Bill No:</th><td>{v.invoice_no || "–"}</td></tr>
        <tr><th>Submission Date:</th><td>{b?.submission_date || "–"}</td></tr>
        <tr><th>Due date of Payment:</th><td>{b?.due_date || "–"}</td></tr>
      </tbody></table>
    </div>
    <div className="pp-title">{title}</div>
    {b?.period_from && <div className="pp-period"><span><strong>From:</strong> {b.period_from}</span><span><strong>To:</strong> {b.period_to}</span></div>}
  </>;
}

function LateRows({ v, cols, money }: { v: DocView; cols: number; money: (x: string) => string }) {
  return <>{(v.bill?.late ?? []).map((l) => (
    <tr key={l.within} className="pp-late"><td colSpan={cols - 1} className="num">Total amount due (If paid within {l.within} ) {l.pct}%</td>
      <td className="num">{money(l.amount)}</td></tr>))}</>;
}

function Paper({ v, monthName }: { v: DocView; month: string; monthName: string }) {
  const m2 = (x: string) => fmt(x, true);
  if (v.kind === "EMB") {
    const s = v.summary ?? [];
    const [pax, fee, others, infants, transits, amount, vat] = s;
    const counts: [string, Cell | undefined][] = [["No. of Passenger", pax], ["No. of Fee Paying Passenger", fee], ["No. of Infants", infants],
      ["No. of Transits", transits], ["No. of Others/BG Staff", others]];
    return (
      <div className="pp-wrap">
        <Legend v={v} />
        <article className="pp-sheet" aria-label="Bill for embarkation, page 1">
          <BillTop v={v} title="BILL FOR EMBARKATION" />
          <table className="pp-table">
            <thead><tr><th style={{ width: 60 }}>SL No.</th><th>Particulars</th><th /><th className="num">Amount</th><th className="num">VAT (15%)</th></tr></thead>
            <tbody>
              <tr><td /><td>(Rate per Passenger {fmt(v.rate, true)} BDT)</td><td /><Fig c={amount} money /><Fig c={vat} money /></tr>
              {counts.map(([label, c], i) => <tr key={label} className="pp-count"><td>{i + 1}</td><td>{label}</td><Fig c={c} /><td /><td /></tr>)}
              {amount && vat && <tr className="pp-total"><td colSpan={3} className="num">Total Amount Due (If paid within Due Date)</td><Fig c={amount} money /><Fig c={vat} money /></tr>}
              <LateRows v={v} cols={5} money={m2} />
            </tbody>
          </table>
          <div className="pp-page">Page 1 of 2</div>
        </article>
        <article className="pp-sheet" aria-label="Bill for embarkation, page 2">
          <CaabHead />
          <div className="pp-title">BILL FOR EMBARKATION</div>
          <div className="pp-billno"><strong>Bill No:</strong> {v.invoice_no}<br /><strong>HIMALAYA AIRLINES</strong><br />
            <strong>Bill Period:</strong> {v.bill?.period_from || ""} <strong style={{ marginLeft: 16 }}>To:</strong> {v.bill?.period_to || ""}</div>
          <div style={{ overflowX: "auto" }}>
            <table className="pp-table pp-grid">
              <thead><tr><th>SI. No.</th><th>Flight No</th><th>Departure date</th><th className="num">Total no of Passenger</th><th className="num">Infant</th>
                <th className="num">Transit</th><th className="num">Others</th><th className="num">No of Fee Paying Passenger</th><th className="num">Amount</th></tr></thead>
              <tbody>{v.rows.map((r, i) => (
                <tr key={r.date} className={!r.on_bill || !r.in_h9 ? "pp-missing" : ""}>
                  <td>{i + 1}</td><td>{flightNo(r.flight, true)}</td>
                  <td>{paperDate(r.date)}{!r.on_bill ? <div className="pp-note">not on CAAB's bill</div> : !r.in_h9 ? <div className="pp-note">not in H9's detail</div> : null}</td>
                  {(["pax", "infant", "transit", "others", "fee"] as const).map((k) => <Fig key={k} c={r[k] as Cell} />)}
                  <Fig c={r.amount as Cell} money /></tr>))}</tbody>
            </table>
          </div>
          <div className="pp-page">Page 2 of 2</div>
        </article>
      </div>);
  }

  if (v.kind === "P7P8") {
    const pairs = v.summary_pairs ?? [];
    const fees = v.fees ?? [];
    const order = [0, 1, 2, 3, 4].filter((i) => pairs[i]);
    const totAmt = fees.length === 2 ? add(fees[0].amount, fees[1].amount) : undefined;
    const totVat = fees.length === 2 ? add(fees[0].vat, fees[1].vat) : undefined;
    const label = (l: string) => l.replace(/^No\. of passenger$/i, "No. of Passenger").replace(/^No\. of fee-paying passenger \(airport development & passenger security\)$/i,
      "No. of Fee Paying Passenger (Airport Development & Passenger Security)").replace(/^No\. of infants$/i, "No. of Infants")
      .replace(/^No\. of transits$/i, "No. of Transits").replace(/^No\. of others \/ BG staff$/i, "No. of Others/BG Staff");
    return (
      <div className="pp-wrap">
        <Legend v={v} />
        <article className="pp-sheet" aria-label="Bill for airport development fee and security fee, page 1">
          <BillTop v={v} title="BILL FOR AIRPORT DEVELOPMENT FEE & SECURITY FEE" />
          <table className="pp-table">
            <thead><tr><th style={{ width: 60 }}>SL No.</th><th>Particulars</th><th className="num">SAARC</th><th className="num">Outside SAARC</th>
              <th className="num">Amount (US$)</th><th className="num">15% VAT (US$)</th></tr></thead>
            <tbody>
              {fees.map((f, i) => <tr key={f.label}><td /><td>{i === 0 ? "(A) Airport Development Fee Per Passenger" : "(B) Passenger Security Fee per Passenger"}</td>
                <td className="num">{f.rate_saarc} US$</td><td className="num">{f.rate_outside} US$</td><Fig c={f.amount} money /><Fig c={f.vat} money /></tr>)}
              {order.map((i, n) => <tr key={pairs[i].label} className="pp-count"><td>{n + 1}</td><td>{label(pairs[i].label)}</td>
                <Fig c={pairs[i].saarc} /><Fig c={pairs[i].outside} /><td /><td /></tr>)}
              {totAmt && totVat && <tr className="pp-total"><td colSpan={4} className="num">Total Amount Due (If paid within Due Date)</td><Fig c={totAmt} money /><Fig c={totVat} money /></tr>}
              <LateRows v={v} cols={6} money={m2} />
            </tbody>
          </table>
          <div className="pp-page">Page 1 of 2</div>
        </article>
        <article className="pp-sheet pp-wide" aria-label="Bill for airport development fee and security fee, page 2">
          <CaabHead />
          <div className="pp-title">BILL FOR AIRPORT DEVELOPMENT FEE & SECURITY FEE</div>
          <div className="pp-billno"><strong>Bill No:</strong> {v.invoice_no}<br /><strong>HIMALAYA AIRLINES</strong><br />
            <strong>Bill Period:</strong> {v.bill?.period_from || ""} <strong style={{ marginLeft: 16 }}>To:</strong> {v.bill?.period_to || ""}</div>
          <div style={{ overflowX: "auto" }}>
            <table className="pp-table pp-grid">
              <thead>
                <tr><th rowSpan={2}>SI. No.</th><th rowSpan={2}>Flight No</th><th rowSpan={2}>Departure date</th>
                  {(v.groups ?? []).map(([k, l]) => <th key={k} colSpan={2} className="pp-group">{({ pax: "Total no of Passenger", infant: "Infant", transit: "Transit", others: "Others", fee: "No of Fee Paying Passenger" } as Record<string, string>)[k] ?? l}</th>)}
                  <th rowSpan={2} className="num">Amount(US$)</th></tr>
                <tr>{(v.groups ?? []).map(([k]) => <Fragment key={k}><th className="num">SAARC</th><th className="num">Outside SAARC</th></Fragment>)}</tr>
              </thead>
              <tbody>{v.rows.map((r, i) => (
                <tr key={r.date} className={!r.on_bill || !r.in_h9 ? "pp-missing" : ""}>
                  <td>{i + 1}</td><td>{flightNo(r.flight, true)}</td>
                  <td>{paperDate(r.date)}{!r.on_bill ? <div className="pp-note">not on CAAB's bill</div> : !r.in_h9 ? <div className="pp-note">not in H9's detail</div> : null}</td>
                  {(v.groups ?? []).map(([k]) => <Fragment key={k}><Fig c={r[`${k}_saarc`] as Cell} /><Fig c={r[`${k}_outside`] as Cell} /></Fragment>)}
                  <Fig c={r.amount as Cell} money /></tr>))}</tbody>
            </table>
          </div>
          <div className="pp-page">Page 2 of 2</div>
        </article>
      </div>);
  }

  // The OW and FATT sheets: every day of the month, every column of the sheet. The columns the system does not use
  // (FOC, diplomats, UN, Hajj ... special passengers) are left blank, as they are on CAAB's sheet.
  const tax = v.kind === "OW" ? "OW Tax" : "FATT";
  const blank = ["FOC Pax", "Dip Pax", "UN Pax", "Hajj Pax", "Strcr Pax", "JICA pax", "Cncr Pax", "WB Staff", "ADB Staff", "E.C. Staff"];
  const t = v.total ?? {};
  const areas = (v.areas ?? []).filter((a, i) => i < 2 || Number(a.pax.caab) || Number(a.pax.h9));
  const grand = Number(v.grand_total?.caab ?? 0);
  const name = v.kind === "OW" ? "CALCULATION OF EXCISE DUTY TAX ( OW TAX )" : "CALCULATION OF FOREIGN AIR TRAVEL TAX ( FATT )";
  const blanks = (n: number) => Array.from({ length: n }, (_, i) => <td key={`b${i}`} className="pp-blank" />);
  return (
    <div className="pp-wrap">
      <Legend v={v} />
      <article className="pp-sheet pp-wide" aria-label={name}>
        <div className="pp-sheet-head"><div>HIMALAYA AIRLINES PVT. LTD.</div><div>{name}</div>
          <div>FOR THE MONTH OF - {monthName.toUpperCase()}</div></div>
        <div style={{ overflowX: "auto" }}>
          <table className="pp-table pp-grid pp-ow">
            <thead>
              <tr><th rowSpan={2}>SL. NO.</th><th rowSpan={2}>Date</th><th rowSpan={2}>Flight No.</th><th rowSpan={2} className="num">Total No of Pax.</th>
                <th rowSpan={2}>FOC Pax</th><th rowSpan={2} className="num">Trnst Pax</th><th rowSpan={2} className="num">CHD 0-5Y</th>
                {blank.slice(1).map((h) => <th key={h} rowSpan={2}>{h}</th>)}
                <th colSpan={3} className="pp-group">CHD 5-12</th><th rowSpan={2}>Spcl Pax</th>
                <th colSpan={4} className="pp-group">Areawise {tax} Payble Pax</th><th rowSpan={2} className="num">Collect Total {tax}</th></tr>
              <tr><th>A - 1</th><th>A - 2</th><th>A - 3</th><th className="num">Ar-1</th><th className="num">Ar-2</th><th className="num">Ar-3</th><th className="num">Total Pax</th></tr>
            </thead>
            <tbody>{v.rows.map((r) => (
              <tr key={r.date} className={r.check ? "pp-missing" : ""}>
                <td>{r.sl}</td><td>{paperDate(r.date, true)}{r.check ? <div className="pp-note">scan: {r.check}</div> : null}</td><td>{flightNo(r.flight, false)}</td>
                <Fig c={r.total as Cell} /><td className="pp-blank" /><Fig c={r.transit as Cell} /><Fig c={r.chd as Cell} />
                {blanks(9)}{blanks(3)}<td className="pp-blank" />
                <Fig c={r.ar1 as Cell} /><Fig c={r.ar2 as Cell} /><Fig c={r.ar3 as Cell} /><Fig c={r.pax as Cell} className="pp-strong" /><td className="pp-blank" />
              </tr>))}</tbody>
            <tfoot><tr><th /><th>TOTAL</th><th />
              <Fig c={t.total} /><td className="pp-blank" /><Fig c={t.transit} /><Fig c={t.chd} />
              {blanks(9)}{blanks(3)}<td className="pp-blank" />
              <Fig c={t.ar1} /><Fig c={t.ar2} /><Fig c={t.ar3} /><Fig c={t.pax} /><Fig c={v.grand_total} money /></tr></tfoot>
          </table>
        </div>
        <div className="pp-foot">
          <table className="pp-areas"><tbody>
            {areas.map((a, i) => <tr key={a.label}><td>Area - {i + 1} Total Passengers</td><Fig c={a.pax} /><td>x {Number(a.rate).toLocaleString("en-US")} =</td><Fig c={a.amount} money /></tr>)}
            <tr className="pp-total"><td colSpan={3} className="num">Total =</td><Fig c={v.grand_total} money /></tr>
          </tbody></table>
          <p className="pp-words">In Word Taka: {takaInWords(grand)}</p>
          <table className="pp-name-area"><thead><tr><th colSpan={2}>NAME AREA</th><th className="num">NO. PAX</th></tr></thead>
            <tbody>
              <tr><td>OUTSIDE SAARC</td><td>AREA - 1</td><Fig c={t.ar1} /></tr>
              <tr><td>SAARC</td><td>AREA - 2</td><Fig c={t.ar2} /></tr>
              {Number(t.ar3?.caab) || Number(t.ar3?.h9) ? <tr><td>REST OF THE WORLD</td><td>AREA - 3</td><Fig c={t.ar3} /></tr> : null}
            </tbody>
            <tfoot><tr><th colSpan={2}>GRAND TOTAL</th><Fig c={t.pax} /></tr></tfoot></table>
        </div>
        <p className="pp-legend" style={{ margin: "8px 0 0" }}>The columns the system does not read (FOC, Dip … E.C. Staff, CHD 5-12, Spcl Pax) are left blank here: check them on CAAB's sheet.</p>
      </article>
    </div>);
}
