import { Fig } from "./MatarPaper";

/* Three more invoices as their agents send them, with the flight log's figure under each and the difference in red:
   Dammam Airports (DACO) and Saudi Ground Services (SGS) at Dammam, and Nepal Airlines Corporation (NAC) at Kathmandu.
   Each invoice is one block of the summary (its lines over its dates), so the flight log's figures come from that
   block's items. */

type Item = { description: string; system_qty: string | null; system_amount: string | null; uploaded_qty: string | null; uploaded_amount: string | null };
export type BlockPair = { key: string; flights: string; items: Item[]; in_log: string[] };
type LogDay = { date: string; flight: string };

const num = (v: string | number | null | undefined) => v === null || v === undefined || v === "" ? 0 : Number(String(v).replace(/,/g, ""));
const fmt = (v: number, d = 2) => v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dmy = (iso: string) => iso ? `${iso.slice(8, 10)}-${MON[Number(iso.slice(5, 7)) - 1]}-${iso.slice(2, 4)}` : "";

function sysOf(pair: BlockPair | undefined, line: string) {
  const it = pair?.items.find((i) => i.description === line);
  return { qty: it?.system_qty == null ? 0 : num(it.system_qty), amount: it?.system_amount == null ? 0 : num(it.system_amount) };
}

function Legend({ who }: { who: string }) {
  return <p className="pp-legend">As {who} sends it. In each box: <span className="pp-caab">{who}'s figure</span>, under it <span className="pp-h9">the flight log's</span>
    {" "}(priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>;
}

/* ------------------------------------------------------------------------------------------- Dammam Airports */

type DacoCharge = { name: string; pax: string; amount: string; vat: string; total: string; line?: string; qty?: string };
type DacoRow = { date: string; flights: string[]; reg: string; cells: string[]; total: string };
type DacoInv = { no: string; title: string; doc_no: string; due: string; period: string; issue: string; charges: DacoCharge[];
  total: string; vat: string; gross: string; words: string; columns: string[]; rows: DacoRow[]; from: string | null; to: string | null };
type DacoUp = { id: string; invoices?: DacoInv[] };

const flat = (f: string) => f.replace(/\s+/g, "").toUpperCase();
function inLog(days: LogDay[], r: DacoRow) {
  if (!r.date) return true;
  const prev = new Date(Date.parse(r.date + "T00:00:00Z") - 86400000).toISOString().slice(0, 10);
  const want = new Set(r.flights.map(flat));
  return days.some((d) => (d.date === r.date || d.date === prev) && (want.size === 0 || want.has(flat(d.flight))));
}

export function DacoPaper({ uploads, pairs, logDays }: { uploads: DacoUp[]; pairs: BlockPair[]; logDays: LogDay[] }) {
  const pair = pairs.find((p) => p.flights.startsWith("DACO"));
  const seen = new Set<string>();
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <Legend who="Dammam Airports" />
      {uploads.map((u) => (u.invoices ?? []).map((inv) => {
        let invSys = 0;
        const shown = inv.charges.map((c) => {
          const line = c.line ?? c.name;
          const first = !seen.has(line) && num(c.amount) !== 0;
          if (first) seen.add(line);
          const s = first ? sysOf(pair, line) : { qty: 0, amount: 0 };
          invSys += s.amount;
          return { c, line, s, first };
        });
        return (
          <div key={`${u.id}-${inv.no}`}>
            <article className="pp-sheet" aria-label={`Dammam Airports ${inv.title} invoice ${inv.no}`}>
              <div className="mt-taxhead" style={{ borderBottom: "1px solid #999", paddingBottom: 4 }}>
                <strong>Invoice Number: {inv.no}</strong><strong>{inv.title} Invoice</strong></div>
              <div className="mt-taxhead">
                <div><strong>Kingdom of Saudi Arabia<br />Dammam Airports</strong><br />3116, King Fahd International Airport Unit No 15<br />
                  Postal Code: 32567-7391, AD Dammam</div>
                <div className="daco-logo">Dammam Airports</div>
              </div>
              <div className="mt-taxhead"><strong>VAT# 310055161710003</strong><strong>Tax Invoice</strong></div>
              <p><strong>Customer Name: Himalaya Airlines</strong></p>
              <table className="pp-meta" style={{ width: "100%" }}><tbody>
                <tr><th>Address</th><td>Gairidhara -2, Kathmandu, Koshi, Nepal</td><th>Customer Number</th><td>1200000371 &nbsp; Airline Code: H9</td></tr>
                <tr><th /><td /><th>Invoice Doc. Number</th><td>{inv.doc_no}</td></tr></tbody></table>
              <table className="pp-table pp-grid"><thead><tr><th>Due Date</th><th>Period of Invoice</th><th>Issue Date</th></tr></thead>
                <tbody><tr><td>{inv.due}</td><td>{inv.period}</td><td>{inv.issue}</td></tr></tbody></table>
              <table className="pp-table pp-grid" style={{ marginTop: 8 }}>
                <thead><tr><th>Charges</th><th className="num">PAX Count</th><th className="num">Amount (SAR)</th><th className="num">Amount (SAR) VAT</th><th className="num">Amount (SAR)</th></tr></thead>
                <tbody>{shown.map(({ c, line, s, first }) => (
                  <tr key={c.name}><td>{c.name}
                    {first && c.qty && num(c.qty) !== s.qty && <div className="pp-note">billed {fmt(num(c.qty), 0)}, flight log {fmt(s.qty, 0)}{line !== c.name ? ` (${line})` : ""}</div>}</td>
                    <td className="num">{c.pax}</td>
                    {first ? <Fig inv={num(c.amount)} sys={s.amount} /> : <td className="num">{c.amount}</td>}
                    <td className="num">{c.vat}</td>
                    {first ? <Fig inv={num(c.total)} sys={s.amount} strong /> : <td className="num">{c.total}</td>}</tr>))}
                  <tr className="pp-total"><td colSpan={2}>Total Invoice Charges</td><Fig inv={num(inv.total)} sys={invSys} strong /><td className="num">{inv.vat}</td>
                    <Fig inv={num(inv.total)} sys={invSys} strong /></tr></tbody>
              </table>
              <p style={{ marginTop: 10 }}><strong>Total : {inv.total} &nbsp;{inv.words}</strong></p>
            </article>
            {inv.rows.length > 0 && (
              <article className="pp-sheet pp-wide" aria-label={`Invoice details ${inv.no}`}>
                <div className="pp-sheet-head"><div className="daco-logo">Dammam Airports</div><strong>Invoice Details</strong></div>
                <div className="mt-taxhead">
                  <div>Invoice Period: {inv.period}<br />( From: {inv.from && dmy(inv.from)} - To: {inv.to && dmy(inv.to)} )<br />Invoice Number: {inv.no}</div>
                  <div>Issue Date: {inv.issue}<br />Agent: 1200000371 Himalaya Airlines<br />Airline: 1200000371 Himalaya Airlines</div>
                </div>
                <div style={{ overflowX: "auto" }}>
                  <table className="pp-table pp-grid mt-table">
                    <thead><tr>{inv.columns.map((c) => <th key={c} className="num">{c}</th>)}<th>Dep. GRG Date</th><th>Aircraft Reg.</th><th>FLT No</th></tr></thead>
                    <tbody>{inv.rows.map((r, i) => {
                      const ok = inLog(logDays, r);
                      return (
                        <tr key={i} className={ok ? "" : "pp-missing"}>
                          {inv.columns.map((_, k) => <td key={k} className="num">{r.cells[k] ?? ""}</td>)}
                          <td>{dmy(r.date)}{!ok && <div className="pp-note">not in the flight log</div>}</td><td>{r.reg}</td>
                          <td>{r.flights.map((f) => f.replace(/^H9/, "")).join(" / ")}</td></tr>);
                    })}</tbody>
                    <tfoot><tr><th className="num">{fmt(inv.rows.reduce((a, r) => a + num(r.total), 0), 2)}</th>
                      <th colSpan={inv.columns.length + 2} style={{ textAlign: "left" }}>Subtotal for Carrier: 1200000371 &nbsp; Item: {inv.rows.length}
                        {" "}&nbsp; Invoice - Total {inv.total} &nbsp; VAT Amount {inv.vat} &nbsp; Gross Amount {inv.gross || inv.total}</th></tr></tfoot>
                  </table>
                </div>
              </article>)}
          </div>);
      }))}
    </div>);
}

/* -------------------------------------------------------------------------------------- Saudi Ground Services */

type SgsLine = { sn: string; name: string; aircraft: string; flight_type: string; qty: string; rate: string; taxable: string;
  vat_rate: string; vat: string; incl: string; line: string };
type SgsInv = { no: string; location: string; customer_ref: string; date: string; terms?: string; supply: string; title: string;
  period: string; amount: string; vat_rate: string; vat: string; total: string; words: string; lines: SgsLine[] };

export function SgsPaper({ uploads, pairs }: { uploads: { id: string; invoices?: SgsInv[] }[]; pairs: BlockPair[] }) {
  const pair = pairs.find((p) => p.flights.startsWith("SGS"));
  const seen = new Set<string>();
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <Legend who="SGS" />
      {uploads.map((u) => (u.invoices ?? []).map((inv) => {
        const rows = inv.lines.map((l) => {
          const first = !seen.has(l.line);
          if (first) seen.add(l.line);
          return { l, first, s: first ? sysOf(pair, l.line) : null };
        });
        const sysTotal = rows.reduce((a, r) => a + (r.s ? r.s.amount : num(r.l.incl)), 0);
        const vatPct = num(inv.vat_rate.replace("%", "")) / 100;
        const sysTaxable = vatPct ? sysTotal / (1 + vatPct) : sysTotal;
        return (
          <div key={`${u.id}-${inv.no}`}>
            <article className="pp-sheet" aria-label={`SGS invoice ${inv.no}`}>
              <div className="mt-taxhead"><div className="sgs-logo">SGS</div><div style={{ textAlign: "center" }}><strong>Tax Invoice</strong></div>
                <div style={{ textAlign: "right" }}><strong>Saudi Ground Services Company</strong></div></div>
              <table className="pp-meta"><tbody>
                <tr><th>INVOICE NO</th><td><strong>{inv.no}</strong></td></tr><tr><th>Location</th><td><strong>{inv.location}</strong></td></tr>
                <tr><th /><td>ORIGINAL</td></tr><tr><th>VAT Group No</th><td><strong>300000776210003</strong></td></tr>
                <tr><th>Customer Name:</th><td>HIMALAYA AIRLINES (PVT) LTD.</td></tr><tr><th>Customer Number:</th><td>42670</td></tr>
                <tr><th>Street Name:</th><td>Gairidhara - 2</td></tr><tr><th>District-City:</th><td>KATHMANDU - KATHMANDU</td></tr>
                <tr><th>Country:</th><td>NP</td></tr></tbody></table>
              <table className="pp-table pp-grid" style={{ marginTop: 8 }}>
                <thead><tr><th>CUSTOMER REF</th><th>SGS REF</th><th>INVOICE DATE</th><th>PAYABLE WITHIN</th><th>SUPPLY DATE</th></tr></thead>
                <tbody><tr><td>{inv.customer_ref}</td><td /><td>{inv.date}</td><td>{inv.terms ?? ""}</td><td>{inv.supply}</td></tr></tbody></table>
              <table className="pp-table pp-grid">
                <tbody>
                  <tr><th colSpan={2} style={{ textAlign: "left" }}>{inv.title}</th></tr>
                  <tr><td>{inv.period}</td><Fig inv={num(inv.amount)} sys={sysTaxable} strong /></tr>
                  <tr><th colSpan={2} style={{ textAlign: "left" }}>VAT</th></tr>
                  <tr><td>{inv.vat_rate}</td><Fig inv={num(inv.vat)} sys={sysTotal - sysTaxable} /></tr>
                  <tr className="pp-total"><td>Total Amount Due Including VAT</td><Fig inv={num(inv.total)} sys={sysTotal} strong /></tr>
                  <tr><td colSpan={2}><strong>Amount in Words</strong><br />{inv.words}</td></tr></tbody></table>
            </article>
            <article className="pp-sheet pp-wide" aria-label={`SGS invoice lines ${inv.no}`}>
              <div className="mt-taxhead"><div className="sgs-logo">SGS</div><div><strong>INVOICE NO &nbsp;{inv.no}</strong></div><div><strong>Saudi Ground Services Company</strong></div></div>
              <div style={{ overflowX: "auto" }}>
                <table className="pp-table pp-grid mt-table">
                  <thead><tr><th>SN</th><th>Nature of Goods and Services</th><th>Aircraft type</th><th>Flight type</th><th>Flight status</th><th>Flight category</th>
                    <th className="num">Qty</th><th className="num">Unit price</th><th className="num">Taxable Amount</th><th>VAT rate</th><th className="num">VAT Total</th>
                    <th className="num">Amount Includes VAT</th></tr></thead>
                  <tbody>{rows.map(({ l, s, first }) => (
                    <tr key={l.sn + l.name} className={first && s && Math.abs(s.amount - num(l.incl)) >= 0.005 ? "pp-missing" : ""}>
                      <td>{l.sn}</td><td>{l.name}{l.line.toLowerCase() !== l.name.toLowerCase() && <div className="pp-note">{l.line}</div>}</td>
                      <td>{l.aircraft}</td><td>{l.flight_type}</td><td /><td />
                      {s ? <Fig inv={num(l.qty)} sys={s.qty} money={false} /> : <td className="num">{l.qty}</td>}
                      <td className="num">{l.rate}</td><td className="num">{l.taxable}</td><td>{l.vat_rate}</td><td className="num">{l.vat}</td>
                      {s ? <Fig inv={num(l.incl)} sys={s.amount} strong /> : <td className="num">{l.incl}</td>}</tr>))}
                    <tr className="pp-total"><td colSpan={8}>Subtotal (Excluding of VAT)</td><td className="num">{fmt(inv.lines.reduce((a, l) => a + num(l.taxable), 0))}</td><td />
                      <td className="num">{inv.vat}</td><Fig inv={num(inv.total)} sys={sysTotal} strong /></tr>
                    <tr className="pp-total"><td colSpan={11}>Grand total including VAT</td><Fig inv={num(inv.total)} sys={sysTotal} strong /></tr></tbody>
                </table>
              </div>
            </article>
          </div>);
      }))}
    </div>);
}

/* ---------------------------------------------------------------------------------- Nepal Airlines Corporation */

type NacRow = { name: string; qty: string; unit: string; rate: string; amount: string; printed: string; kind: string; line?: string };
type NacLess = { label: string; qty: string; rate: string; amount: string; one_leg: boolean };
type NacInv = { no: string; bill_date: string; due_date: string; from: string; to: string; rows: NacRow[]; less: NacLess[];
  sub_a: string; sub_b: string; taxable: string; vat: string; total: string; name: string; vat_no: string };
type NacLetter = { ref: string; date: string; period: string; rows: { no: string; date: string; due: string; taxable: string; vat: string; total: string }[] };
const NAC_BASIC = "Basic handling A319/A320 (MTOW 50,000-100,000 kg, after discounts)";

export function NacPaper({ uploads, pairs }: { uploads: { id: string; invoices?: NacInv[]; letter?: NacLetter | null }[]; pairs: BlockPair[] }) {
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <Legend who="NAC" />
      {uploads.map((u) => (
        <div key={u.id}>
          {u.letter && (
            <article className="pp-sheet" aria-label="NAC cover letter">
              <div className="mt-taxhead"><div className="nac-logo">Nepal Airlines</div><div /></div>
              <div className="mt-taxhead"><div>Ref: {u.letter.ref}</div><div>Date: {u.letter.date}</div></div>
              <p>To,<br />Himalaya Airlines (H9),<br />Gairidhara, Kathmandu, Nepal</p>
              <p style={{ textAlign: "center" }}>Subject: <strong><u>Settlement of Invoice Amount.</u></strong></p>
              <p>We are enclosing herewith the invoice of Ground Handling Services provided to your <strong>Schedule flight/Charter flight</strong> at
                {" "}<strong>KTM</strong> for the period <strong>{u.letter.period}.</strong></p>
              <table className="pp-table pp-grid"><thead><tr><th>Tax Invoice</th><th>Invoice Date</th><th>Due Date</th><th>Name of Airlines</th>
                <th className="num">Taxable Amt</th><th className="num">VAT(13%)</th><th className="num">Total Amt</th></tr></thead>
                <tbody>{u.letter.rows.map((r) => <tr key={r.no}><td>{r.no}</td><td>{dmy(r.date)}</td><td>{dmy(r.due)}</td><td>HIMALAYA AIRLINES</td>
                  <td className="num">${r.taxable}</td><td className="num">${r.vat}</td><td className="num"><strong>${r.total}</strong></td></tr>)}
                  <tr className="pp-total"><td /><td>Total</td><td colSpan={4} /><td className="num">${fmt(u.letter.rows.reduce((a, r) => a + num(r.total), 0))}</td></tr></tbody></table>
            </article>)}
          {(u.invoices ?? []).map((inv) => {
            const pair = pairs.find((p) => p.flights === inv.no);
            const basic = sysOf(pair, NAC_BASIC);
            const basicRate = num(inv.rows.find((r) => r.kind === "mtow" && /50000/.test(r.name) && !/CHT/.test(r.name))?.rate ?? 2200);
            const sysGross = basic.qty * basicRate;
            const sysLess = sysGross - basic.amount;
            const sysOther = inv.rows.filter((r) => r.kind !== "mtow").reduce((a, r) => a + sysOf(pair, r.line ?? "").amount, 0);
            const sysTaxable = sysGross - sysLess + sysOther;
            const group = (k: string) => inv.rows.filter((r) => r.kind === k);
            const row = (r: NacRow) => {
              const isBasic = r.kind === "mtow" && /50000/.test(r.name) && !/CHT/.test(r.name);
              const s = r.kind === "mtow" ? (isBasic ? { qty: basic.qty, amount: sysGross } : null) : sysOf(pair, r.line ?? "");
              const strongName = num(r.qty) > 0;
              return (
                <tr key={r.name} className={s && (Math.abs(s.amount - num(r.amount)) >= 0.005) ? "pp-missing" : ""}>
                  <td style={{ textAlign: "left" }}>{strongName ? <strong>{r.name}</strong> : r.name}</td>
                  {s ? <Fig inv={num(r.qty)} sys={s.qty} money={false} /> : <td className="num">{num(r.qty) || ""}</td>}
                  <td>{r.unit}</td><td>@</td><td>USD</td><td className="num">{r.rate}</td>
                  {s ? <Fig inv={num(r.amount)} sys={s.amount} strong /> : <td className="num">{num(r.amount) ? fmt(num(r.amount)) : "-"}</td>}</tr>);
            };
            return (
              <article key={inv.no} className="pp-sheet" aria-label={`NAC tax invoice ${inv.no}`}>
                <div className="mt-taxhead"><div className="nac-logo">Nepal Airlines</div>
                  <div style={{ textAlign: "center" }}><strong style={{ fontSize: 15 }}>NEPAL AIRLINES CORPORATION</strong><br /><strong>FINANCE DEPARTMENT</strong><br />
                    P.O. Box: 401, Kathmandu, Nepal<br /><strong>VAT No. 500151781</strong><br /><strong><u>TAX INVOICE</u></strong></div><div /></div>
                <div className="mt-taxhead">
                  <table className="pp-meta"><tbody><tr><th>NAME</th><td>: <strong>{inv.name}</strong></td></tr><tr><th>VAT NO.</th><td>: {inv.vat_no}</td></tr>
                    <tr><th>ADDRESS</th><td>:</td></tr></tbody></table>
                  <table className="pp-meta"><tbody><tr><th>INVOICE NO</th><td><strong>{inv.no}</strong></td></tr><tr><th>BILL DATE :</th><td>{dmy(inv.bill_date)}</td></tr>
                    <tr><th>DUE DATE :</th><td>{dmy(inv.due_date)}</td></tr><tr><th>PERIOD</th><td>{inv.from && `${MON[Number(inv.from.slice(5, 7)) - 1].toUpperCase()} ${inv.from.slice(0, 4)}`}</td></tr></tbody></table>
                </div>
                <table className="pp-table pp-grid">
                  <thead><tr><th colSpan={7}>YOUR ACCOUNT HAS BEEN DEBITED AS PER PARTICULARS GIVEN BELOW:-</th></tr>
                    <tr><th style={{ width: "40%" }}>PARTICULARS</th><th className="num">Qty</th><th /><th /><th /><th className="num">Rate</th><th className="num">AMOUNT IN USD</th></tr></thead>
                  <tbody>
                    <tr><td colSpan={7}>GROUND SERVICES AND EQUIPMENT PROVIDED TO YOUR<br /><strong>FLIGHTS DURING {inv.from.slice(8)}-{inv.to.slice(8)} {MON[Number(inv.from.slice(5, 7)) - 1]?.toUpperCase()} {inv.from.slice(0, 4)} AS ATTACHED:-</strong></td></tr>
                    {group("mtow").map(row)}
                    {group("cargo").map(row)}
                    <tr><td colSpan={7}><strong>Extra Services</strong></td></tr>
                    {group("extra").map(row)}
                    <tr className="pp-total"><td colSpan={6} className="num">SUB TOTAL A</td><Fig inv={num(inv.sub_a)} sys={sysGross + sysOther} strong /></tr>
                    <tr><td colSpan={7}><strong>LESS:</strong></td></tr>
                    {inv.less.map((x) => <tr key={x.label}><td>{x.label}</td><td className="num">{x.qty}</td><td>FLIGHTS</td><td>@</td><td>USD</td>
                      <td className="num">({x.rate})</td><td className="num">({x.amount})</td></tr>)}
                    <tr className="pp-total"><td colSpan={6} className="num">SUB TOTAL B</td><Fig inv={num(inv.sub_b)} sys={sysLess} strong /></tr>
                    <tr><td colSpan={6} className="num">Taxable Amount</td><Fig inv={num(inv.taxable)} sys={sysTaxable} strong /></tr>
                    <tr><td colSpan={6} className="num">Add 13 % VAT</td><Fig inv={num(inv.vat)} sys={Math.round(sysTaxable * 13) / 100} /></tr>
                    <tr className="pp-total"><td colSpan={6} className="num">Total Amount</td><Fig inv={num(inv.total)} sys={Math.round(sysTaxable * 113) / 100} strong /></tr>
                  </tbody>
                </table>
                {pair && pair.in_log.length > 0 && <p className="pp-legend">Flight log, {inv.from.slice(8)}-{inv.to.slice(8)}: {pair.in_log.length} flights.</p>}
              </article>);
          })}
        </div>))}
    </div>);
}
