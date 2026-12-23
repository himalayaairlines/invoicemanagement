/* Doha, MATAR: the invoice laid out as MATAR sends it (the billing statement, a row per departure with a column per
   charge, and the tax invoice page), with the flight log's figure under each of MATAR's and the difference in red. */

type Item = { description: string; system_qty: string | null; system_amount: string | null; uploaded_qty: string | null; uploaded_amount: string | null };
export type MatarPair = { key: string; date: string; flights: string; in_log: string[]; on_invoice: boolean; in_system: boolean;
  std: string | null; reg: string; service: string; transfer: number | null; transit: number | null; pax_out: number | null;
  system_amount: string; uploaded_amount: string | null; invoice_total: string | null; flag: boolean; items: Item[] };
type Up = { id: string; invoice_no: string; invoice_date?: string; period_from: string; period_to: string; grand_total: string | null };

const COLS: [string, string][] = [["Landing", "Landing Fee"], ["Parking", "Parking Charge"], ["PLB", "Aerobridge Usage Charge"],
  ["GPU", "GPU Usage Charge"], ["ACU", "ACU Usage Charge"], ["FEGP", "FEGP Usage Charge"], ["ADF", "Airport Development Fees"],
  ["PFC", "Passenger Facility Charges"], ["PSSF", "Passenger Safety & Security Fees"]];
// The tax invoice page lists the charges in this order.
const INVOICE_ORDER: [string, string][] = [["Airport Development Fees", "Airport Development Fees"], ["Passenger Facility Charges", "Passenger Facility Charges"],
  ["Passenger Safety & Security Fees", "Passenger Safety & Security Fees"], ["Landing Fee", "Landing Fee"], ["Parking Charge", "Parking Charge"],
  ["Aerobridge Usage Charge", "Aerobridge Usage Charge"], ["GPU Usage Charge", "GPU Usage Charge"], ["ACU Usage Charge", "ACU Usage Charge"],
  ["FEGP Usage Charge", "FEGP Usage Charge"]];

const n = (v: string | number | null | undefined) => v === null || v === undefined ? null : Number(v);
const money = (v: number | null) => v === null ? "-" : v === 0 ? "-" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dmy = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`;
const period = (f: string, t: string) => `From ${Number(f.slice(8, 10))}-${Number(t.slice(8, 10))} ${MON[Number(f.slice(5, 7)) - 1]} ${f.slice(0, 4)}`;

/** MATAR's figure, the flight log's under it, and the difference when they differ. */
export function Fig({ inv, sys, money: m = true, strong = false }: { inv: number | null; sys: number | null; money?: boolean; strong?: boolean }) {
  const a = inv ?? 0, b = sys ?? 0;
  const off = Math.abs(a - b) >= 0.005;
  const f = (v: number | null) => m ? money(v) : v === null ? "-" : v === 0 ? "-" : v.toLocaleString("en-US", { minimumFractionDigits: 2 });
  return (
    <td className={`num pp-fig${off ? " pp-off" : ""}${strong ? " pp-strong" : ""}`}>
      <span className="pp-caab">{inv === null ? "" : f(inv)}</span>
      {(off || (a !== 0 && sys !== null)) && <span className="pp-h9">{f(sys)}</span>}
      {off && <span className="pp-diff">{a - b > 0 ? "+" : ""}{m ? (a - b).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : a - b}</span>}
    </td>);
}

export default function MatarPaper({ uploads, pairs, from, to }: { uploads: Up[]; pairs: MatarPair[]; from: string; to: string }) {
  const sorted = [...pairs].sort((a, b) => (a.std ?? a.date).localeCompare(b.std ?? b.date));
  const sheets = uploads.length ? uploads : [{ id: "none", invoice_no: "", period_from: from, period_to: to, grand_total: null } as Up];
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <p className="pp-legend">As MATAR sends it. In each box: <span className="pp-caab">MATAR's figure</span>, under it <span className="pp-h9">the flight log's</span>
        {" "}(priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>
      {sheets.map((u) => {
        const rows = sorted.filter((p) => p.date >= u.period_from && p.date <= u.period_to && p.date >= from && p.date <= to);
        const amt = (p: MatarPair, d: string, side: "uploaded_amount" | "system_amount") => {
          const it = p.items.find((i) => i.description === d);
          return it ? n(it[side]) ?? 0 : 0;
        };
        const pax = (p: MatarPair) => n(p.items.find((i) => i.description === "Airport Development Fees")?.system_qty) ?? 0;
        const sum = (f: (p: MatarPair) => number) => rows.reduce((a, p) => a + f(p), 0);
        const invLines = INVOICE_ORDER.map(([d, label]) => {
          const inv = sum((p) => amt(p, d, "uploaded_amount")), sys = sum((p) => amt(p, d, "system_amount"));
          return { d, label, inv, sys };
        }).filter((x) => x.inv || x.sys);
        const invTotal = invLines.reduce((a, x) => a + x.inv, 0), sysTotal = invLines.reduce((a, x) => a + x.sys, 0);
        return (
          <div key={u.id}>
            <article className="pp-sheet pp-wide" aria-label={`MATAR billing statement ${u.invoice_no}`}>
              <div className="mt-head">
                <div><div>Terminal(TER) <strong>HIA</strong></div><div>Airline Name <strong>Himalaya Airlines Pvt. Ltd</strong></div><div>Arr.Service Description (All)</div></div>
                <div className="mt-title"><strong>ADF, PFC, PSSF, Landing, Parking, PLB, GPU, ACU &amp; FEGP Billing Statement</strong>
                  <div>{period(u.period_from, u.period_to)}</div><div>Customer Name: Himalaya Airlines Pvt. Ltd</div></div>
              </div>
              <div style={{ overflowX: "auto" }}>
                <table className="pp-table pp-grid mt-table">
                  <thead><tr><th>Airborne Date &amp; Time</th><th>Registration No.</th><th>Departure Flight No.</th><th>Dep. Service</th>
                    <th className="num">Transfer Pax</th><th className="num">Transit Pax</th><th className="num">Total PAX</th>
                    {COLS.map(([h]) => <th key={h} className="num">{h}</th>)}<th className="num">Total Charges Net</th></tr></thead>
                  <tbody>{rows.map((p) => (
                    <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                      <td style={{ whiteSpace: "nowrap" }}>{dmy(p.date)} {p.std ? p.std.slice(11, 16) : ""}
                        {!p.on_invoice ? <div className="pp-note">in the flight log, not on MATAR's statement</div>
                          : !p.in_system ? <div className="pp-note">not in the flight log</div> : null}</td>
                      <td>{p.reg || "–"}</td><td>{p.on_invoice ? p.flights.replace(/\s*\/.*/, "") : p.in_log.join(", ")}</td><td>{p.service || ""}</td>
                      <td className="num">{p.transfer ? p.transfer.toFixed(2) : "-"}</td><td className="num">{p.transit ? p.transit.toFixed(2) : "-"}</td>
                      <Fig inv={p.on_invoice ? p.pax_out : null} sys={p.in_system ? pax(p) : null} money={false} />
                      {COLS.map(([h, d]) => <Fig key={h} inv={p.on_invoice ? amt(p, d, "uploaded_amount") : null} sys={amt(p, d, "system_amount")} />)}
                      <Fig inv={p.on_invoice ? n(p.uploaded_amount) : null} sys={n(p.system_amount)} strong />
                    </tr>))}</tbody>
                  <tfoot><tr><th colSpan={4}>Total (QAR)</th>
                    <td className="num">{money(sum((p) => p.transfer ?? 0))}</td><td className="num">{money(sum((p) => p.transit ?? 0))}</td>
                    <Fig inv={sum((p) => (p.on_invoice ? p.pax_out ?? 0 : 0))} sys={sum((p) => (p.in_system ? pax(p) : 0))} money={false} />
                    {COLS.map(([h, d]) => <Fig key={h} inv={sum((p) => amt(p, d, "uploaded_amount"))} sys={sum((p) => amt(p, d, "system_amount"))} />)}
                    <Fig inv={sum((p) => n(p.uploaded_amount) ?? 0)} sys={sum((p) => n(p.system_amount) ?? 0)} strong /></tr></tfoot>
                </table>
              </div>
            </article>
            <article className="pp-sheet" aria-label={`MATAR tax invoice ${u.invoice_no}`}>
              <div className="mt-taxhead"><div><strong>TAX INVOICE</strong></div>
                <div>Himalaya Airlines Pvt. Ltd<br />P.O. Box: 20299<br />Doha<br />Qatar</div>
                <table className="pp-meta"><tbody><tr><th>Doc No:</th><td>{u.invoice_no || "–"}</td></tr><tr><th>Date:</th><td>{u.invoice_date || "–"}</td></tr></tbody></table></div>
              <table className="pp-table">
                <thead><tr><th>Item No.</th><th>Particulars</th><th className="num">Amount (QAR)</th><th className="num">VAT (%)</th><th className="num">VAT(QAR)</th><th className="num">Total (QAR)</th></tr></thead>
                <tbody>{invLines.map((x, i) => (
                  <tr key={x.d}><td>{i + 1}</td><td>{x.label} | {period(u.period_from, u.period_to).replace("From ", "")}</td>
                    <Fig inv={x.inv} sys={x.sys} /><td className="num">0</td><td /><Fig inv={x.inv} sys={x.sys} /></tr>))}
                  <tr className="pp-total"><td colSpan={2} className="num">Amount in QAR:</td><Fig inv={invTotal} sys={sysTotal} strong /><td /><td /><Fig inv={invTotal} sys={sysTotal} strong /></tr>
                </tbody>
              </table>
              {u.grand_total && Math.abs(Number(u.grand_total) - invTotal) >= 0.005 && (
                <p className="pp-legend" style={{ marginTop: 8 }}>The invoice's total is {money(Number(u.grand_total))}: only the flights in the dates chosen are shown.</p>)}
            </article>
          </div>);
      })}
    </div>);
}
