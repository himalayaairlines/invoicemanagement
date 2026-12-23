import { Fig, type MatarPair } from "./MatarPaper";

/* Dubai, dnata: the invoice as dnata sends it (page 1, the tax invoice with a line per service; then the flight and
   service details attachment, a block per turnaround), with the flight log's figure under each of dnata's and the
   difference in red. */

type Pair = MatarPair & { flight_in: string; flight_out: string; type: string; sta: string | null; ata: string | null; atd: string | null;
  pax_in: number | null };
type Side = { qty: string; rate: string; amount: string } | null;
type Line = { key: string; description: string; type: string; system: Side; uploaded: Side };
type Up = { id: string; invoice_no: string; invoice_date?: string; period_from: string; period_to: string };

const n = (v: string | null | undefined) => v === null || v === undefined ? 0 : Number(v);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const dt = (iso: string | null) => iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)} ${iso.slice(11, 16)}` : "–";
const fno = (f: string) => f ? f.replace(/^H9/, "H9 ") : "–";

export default function DnataPaper({ uploads, pairs, lines, from, to }: { uploads: Up[]; pairs: Pair[]; lines: Line[]; from: string; to: string }) {
  const rows = [...pairs].filter((p) => p.date >= from && p.date <= to).sort((a, b) => (a.sta ?? a.std ?? a.date).localeCompare(b.sta ?? b.std ?? b.date));
  const u = uploads[0];
  const total = (side: "uploaded" | "system") => lines.reduce((a, l) => a + n(l[side]?.amount), 0);
  const m = (u?.period_from ?? from);
  let no = 0;
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <p className="pp-legend">As dnata sends it. In each box: <span className="pp-caab">dnata's figure</span>, under it <span className="pp-h9">the flight log's</span>
        {" "}(priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>
      <article className="pp-sheet" aria-label="dnata tax invoice">
        <div className="mt-taxhead"><div className="dn-logo">dnata</div><div style={{ fontSize: 16 }}><strong>Tax Invoice</strong></div><div /></div>
        <div className="mt-taxhead">
          <div>P.O.Box 1515<br />Dubai - U.A.E.</div>
          <table className="pp-meta"><tbody><tr><th>Tax Invoice Number:</th><td>{uploads.map((x) => x.invoice_no).join(", ") || "–"}</td></tr>
            <tr><th>Invoice Date:</th><td>{u?.invoice_date || "–"}</td></tr></tbody></table>
        </div>
        <div style={{ marginBottom: 8 }}><strong>Customer Account Code:</strong> DAH232<br />HIMALAYA AIRLINES PVT LTD<br />Gairidhara -2, Kathmandu , Nepal</div>
        <p>To debit your account for services provided in the month of {MONTHS[Number(m.slice(5, 7)) - 1]}, {m.slice(0, 4)}.</p>
        <table className="pp-table">
          <thead><tr><th>DESCRIPTION</th><th className="num">QUANTITY</th><th>A/C TYPE</th><th className="num">RATE (AED)</th><th className="num">AMOUNT (AED)</th>
            <th className="num">VAT (AED)</th><th className="num">TOTAL (AED)</th></tr></thead>
          <tbody>{lines.map((l) => (
            <tr key={l.key} className={!l.uploaded ? "pp-missing" : ""}>
              <td>{l.description}{!l.uploaded && <div className="pp-note">in the flight log, not on dnata's invoice</div>}
                {!l.system && <div className="pp-note">not in the flight log</div>}</td>
              <Fig inv={l.uploaded ? n(l.uploaded.qty) : null} sys={n(l.system?.qty)} money={false} /><td>{l.type}</td>
              <Fig inv={l.uploaded ? n(l.uploaded.rate) : null} sys={l.system ? n(l.system.rate) : null} />
              <Fig inv={l.uploaded ? n(l.uploaded.amount) : null} sys={n(l.system?.amount)} /><td className="num">0.00</td>
              <Fig inv={l.uploaded ? n(l.uploaded.amount) : null} sys={n(l.system?.amount)} strong /></tr>))}
            <tr className="pp-total"><td colSpan={4}>Grand Total (AED):</td><Fig inv={total("uploaded")} sys={total("system")} strong /><td className="num">0.00</td>
              <Fig inv={total("uploaded")} sys={total("system")} strong /></tr>
          </tbody>
        </table>
      </article>
      <article className="pp-sheet pp-wide" aria-label="Flight and service details attachment">
        <div className="dn-attach"><span>INVOICE NO: {uploads.map((x) => x.invoice_no).join(", ")}</span><span>CUSTOMER NO: DAH232</span><span>EVENT TYPE: FLIGHT</span></div>
        <table className="pp-table dn-table">
          <thead><tr><th>NO.</th><th>DESCRIPTION</th><th className="num">QUANTITY</th><th className="num">SINGLEPRICE (AED)</th><th className="num">AMOUNT (AED)</th>
            <th className="num">VAT (AED)</th><th className="num">TOTAL (AED)</th></tr></thead>
          {rows.map((p) => (
            <tbody key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
              <tr className="dn-flight"><td colSpan={7}>
                <div className="dn-grid">
                  <span><strong>FLIGHT IN:</strong> {fno(p.flight_in)}</span><span><strong>FLIGHT OUT:</strong> {fno(p.flight_out)}</span>
                  <span><strong>TYPE:</strong> {p.type || "–"}</span><span><strong>PAX IN:</strong> {p.pax_in ?? "–"}</span><span><strong>PAX OUT:</strong> {p.pax_out ?? "–"}</span>
                  <span>STA: {dt(p.sta)}</span><span>STD: {dt(p.std)}</span><span>ATA: {dt(p.ata)}</span><span>ATD: {dt(p.atd)}</span>
                  {!p.on_invoice && <span className="pp-note">in the flight log ({p.in_log.join(", ")}), not on dnata's invoice</span>}
                  {!p.in_system && <span className="pp-note">not in the flight log</span>}
                </div></td></tr>
              {p.items.map((i) => {
                no += 1;
                const q = n(i.uploaded_qty), a = n(i.uploaded_amount), sq = n(i.system_qty), sa = n(i.system_amount);
                return (
                  <tr key={`${p.key}-${i.description}`}>
                    <td>{String(no).padStart(5, "0")}</td><td>{i.description}</td>
                    <Fig inv={i.uploaded_qty !== null ? q : null} sys={i.system_qty !== null ? sq : null} money={false} />
                    <Fig inv={i.uploaded_qty !== null && q ? a / q : null} sys={i.system_qty !== null && sq ? sa / sq : null} />
                    <Fig inv={i.uploaded_amount !== null ? a : null} sys={i.system_amount !== null ? sa : null} /><td className="num">0.00</td>
                    <Fig inv={i.uploaded_amount !== null ? a : null} sys={i.system_amount !== null ? sa : null} /></tr>);
              })}
              <tr className="pp-total"><td colSpan={4} className="num">Flight Total:</td>
                <Fig inv={p.on_invoice ? n(p.uploaded_amount) : null} sys={n(p.system_amount)} strong /><td /><Fig inv={p.on_invoice ? n(p.uploaded_amount) : null} sys={n(p.system_amount)} strong /></tr>
            </tbody>))}
        </table>
      </article>
    </div>);
}
