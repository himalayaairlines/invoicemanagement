import { Fig, type MatarPair } from "./MatarPaper";

/* Dhaka, Biman: the ground handling bill as Biman sends it (the covering letter's reference and total, then a row
   per flight with a column per charge), with the flight log's figure under each of Biman's and the difference in red. */

type Pair = MatarPair & { flight_out: string; type: string; serial?: string };
type Up = { id: string; invoice_no: string; invoice_date?: string; period_from: string; period_to: string; grand_total: string | null };

const COLS: [string, string][] = [["BASIC", "Basic Ground Handling Charge"], ["DCS CHARGE", "DCS"], ["HEAD SET", "Head set"], ["PAX STEP", "Pax step"],
  ["RAMP COACH", "Ramp coach"], ["WCHR", "WCHR"], ["AIR START", "Air start"], ["EX TOW BAR", "Extra tow bar"], ["EX PUSH", "Extra push back"],
  ["B/PASS", "B/PASS (boarding pass)"], ["B/TAG", "B/TAG (baggage tag)"]];
const MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"];
const n = (v: string | null | undefined) => v === null || v === undefined ? 0 : Number(v);
const d2 = (iso: string) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(2, 4)}`;
const reg = (r: string) => r ? r.replace(/^9N/, "9N-") : "–";

export default function BimanPaper({ uploads, pairs, from, to }: { uploads: Up[]; pairs: Pair[]; from: string; to: string }) {
  const rows = [...pairs].filter((p) => p.date >= from && p.date <= to).sort((a, b) => a.date.localeCompare(b.date));
  const amt = (p: Pair, d: string, side: "uploaded_amount" | "system_amount") => n(p.items.find((i) => i.description === d)?.[side]);
  const sum = (f: (p: Pair) => number) => rows.reduce((a, p) => a + f(p), 0);
  const month = MONTHS[Number(from.slice(5, 7)) - 1] + " " + from.slice(0, 4);
  const u = uploads.find((x) => x.invoice_no) ?? uploads[0];        // the typed bill (scanned forms have no reference)
  const total = sum((p) => (p.on_invoice ? n(p.uploaded_amount) : 0));
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <p className="pp-legend">As Biman sends it. In each box: <span className="pp-caab">Biman's figure</span>, under it <span className="pp-h9">the flight log's</span>
        {" "}(priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>
      {u && (
        <article className="pp-sheet" aria-label="Biman covering letter">
          <div className="mt-taxhead"><div>REF: {u.invoice_no || "–"}</div><div>Date: {u.invoice_date || "–"}</div></div>
          <p>Station Manager<br />Himalaya Airlines (H9)<br />HSIA, Dhaka-1229.</p>
          <p><strong>Sub: Ground Handling Bill USD ${u.grand_total ? Number(u.grand_total).toLocaleString("en-US", { minimumFractionDigits: 2 }).replace(/,/g, "") : "–"} for {month}.</strong></p>
          <p className="pp-legend">The bill's total; the flight log's total for these flights is {sum((p) => n(p.system_amount)).toLocaleString("en-US", { minimumFractionDigits: 2 })}.</p>
        </article>)}
      <article className="pp-sheet pp-wide" aria-label="Biman ground handling bill">
        <div className="pp-sheet-head"><div><strong>FOREIGN CARRIER HANDLING UNIT</strong> BANGLADESH AIRLINES AIRPORT SERVICES</div>
          <div>HAZRAT SHAH JALAL INT`L AIRPORT</div><div><strong>SUB: GROUND HANDLING BILL (USD) FOR THE MONTH OF {month}.</strong></div>
          <div>Ground Handling Bill of Himalaya Airlines (H9) for {month}</div></div>
        <div style={{ overflowX: "auto" }}>
          <table className="pp-table pp-grid mt-table">
            <thead><tr><th>SL</th><th>FLT</th><th>DATE</th><th>BILL FORM</th><th>REG</th><th className="num">PAX</th><th>A/C TYPE</th>
              {COLS.map(([h]) => <th key={h} className="num">{h}</th>)}<th className="num">TOTAL USD</th></tr></thead>
            <tbody>{rows.map((p, i) => (
              <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                <td>{i + 1}</td><td>{p.flight_out || p.in_log.join(", ")}</td>
                <td>{d2(p.date)}{!p.on_invoice ? <div className="pp-note">in the flight log, not billed</div> : !p.in_system ? <div className="pp-note">not in the flight log</div> : null}</td>
                <td>{p.serial || ""}</td><td>{reg(p.reg)}</td><td className="num">{p.pax_out ?? "–"}</td><td>{p.type || ""}</td>
                {COLS.map(([h, d]) => <Fig key={h} inv={p.on_invoice ? amt(p, d, "uploaded_amount") : null} sys={amt(p, d, "system_amount")} />)}
                <Fig inv={p.on_invoice ? n(p.uploaded_amount) : null} sys={n(p.system_amount)} strong /></tr>))}</tbody>
            <tfoot><tr><th colSpan={5}>Total</th><td className="num">{sum((p) => p.pax_out ?? 0)}</td><td />
              {COLS.map(([h, d]) => <Fig key={h} inv={sum((p) => amt(p, d, "uploaded_amount"))} sys={sum((p) => amt(p, d, "system_amount"))} />)}
              <Fig inv={total} sys={sum((p) => n(p.system_amount))} strong /></tr></tfoot>
          </table>
        </div>
      </article>
    </div>);
}
