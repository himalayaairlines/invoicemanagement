import { Fig } from "./MatarPaper";

/* Kuala Lumpur, Malaysia Airports (Sepang): the invoice listing as Malaysia Airports sends it (one row per invoice),
   with the flight log's figure for the same charge and dates under each amount and the difference in red. */

export type KliaRow = {
  no: number; invoice_no: string; document_no: string; invoice_date: string; due_date: string; amount: string;
  description: string; charge: string | null; charge_name: string; from: string | null; to: string | null;
  system_qty: string | null; system_amount: string | null; difference: string | null; flights: string[]; flag: boolean;
};

const n = (v: string | null | undefined) => v === null || v === undefined ? 0 : Number(v);

export default function KliaPaper({ rows }: { rows: KliaRow[] }) {
  const inv = rows.reduce((a, r) => a + n(r.amount), 0);
  const sys = rows.reduce((a, r) => a + n(r.system_amount), 0);
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <p className="pp-legend">As Malaysia Airports sends it. In each row: <span className="pp-caab">Malaysia Airports' amount</span>, under it <span className="pp-h9">the flight log's</span>
        {" "}for the same charge and dates (priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>
      {rows.length === 0 ? <p className="pp-legend">No invoice listing uploaded for these dates.</p> : (
        <article className="pp-sheet pp-wide" aria-label="Malaysia Airports invoice listing">
          <div className="mt-taxhead"><div className="pos-logo">Malaysia Airports</div><div style={{ fontSize: 16 }}><strong>Invoice Listing</strong></div><div>KUL Sepang</div></div>
          <div style={{ overflowX: "auto" }}>
            <table className="pp-table pp-grid mt-table">
              <thead><tr><th>#</th><th>Customer Name</th><th>Invoice No.</th><th>Document No.</th><th>Invoice Date</th><th>Invoice Due Date</th>
                <th className="num">Outstanding Amount</th><th>Invoice Description</th><th className="num">Flight log qty</th></tr></thead>
              <tbody>{rows.map((r, i) => (
                <tr key={`${r.invoice_no}-${i}`} className={r.flag ? "pp-missing" : ""}>
                  <td>{r.no || i + 1}</td><td>HIMALAYA AIRLINES PVT LTD</td><td>{r.invoice_no}</td><td>{r.document_no}</td>
                  <td>{r.invoice_date}</td><td>{r.due_date}</td>
                  <Fig inv={n(r.amount)} sys={r.system_amount === null ? null : n(r.system_amount)} strong />
                  <td>{r.description}
                    {r.charge ? <div className="pp-note">{r.charge_name}{r.from ? `, ${r.from}${r.to && r.to !== r.from ? ` to ${r.to}` : ""}` : ""}
                      {r.flights.length > 0 ? `: ${r.flights.length} flight${r.flights.length > 1 ? "s" : ""} in the flight log` : ": no flights in the flight log"}</div>
                      : <div className="pp-note">charge not recognised, check by hand</div>}</td>
                  <td className="num">{r.system_qty ?? ""}</td></tr>))}
              </tbody>
              <tfoot><tr><th colSpan={6} className="num">TOTAL</th><Fig inv={inv} sys={sys} strong /><td /><td /></tr></tfoot>
            </table>
          </div>
        </article>)}
    </div>);
}
