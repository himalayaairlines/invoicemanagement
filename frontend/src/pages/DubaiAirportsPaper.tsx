import { Fig, type MatarPair } from "./MatarPaper";

/* Dubai, Dubai Airports: the PDF as Dubai Airports sends it, a tax invoice per charge followed by its detail report
   (PFC, PSSF, API, landing and parking, PSC), with the flight log's figure under each of Dubai Airports' and the
   difference in red. */

type Pair = MatarPair & { flight_in: string; flight_out: string; ata: string | null; atd: string | null; parking_time: string; pax_in: number | null };
type Up = { id: string; invoice_no: string; invoice_date?: string; period_from: string; period_to: string; invoices?: { no: string; lines: [string, string][] }[] };

const n = (v: string | null | undefined) => v === null || v === undefined ? 0 : Number(v);
const dm = (iso: string | null) => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}-${iso.slice(11, 16)}` : "";
const dmy = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`;
const him = (f: string) => f ? f.replace(/^H9/, "HIM") : "";

const REPORTS: { test: string; title: string; kind: "pax" | "api" | "move"; names: string[]; what: string }[] = [
  { test: "Passenger Facility Fees", title: "AIRCRAFT WISE PFC DETAILS", kind: "pax", names: ["Passenger Facility Fees"], what: "PASSENGER FACILITY" },
  { test: "PSSF", title: "AIRCRAFT WISE PSSF DETAILS", kind: "pax", names: ["PSSF"], what: "PASSENGER SAFETY AND SECURITY" },
  { test: "API - Payable to MOF", title: "AIRCRAFT WISE API DETAILS", kind: "api", names: ["API - Payable to MOF", "API - Payable to DOF"], what: "ADVANCE PASSENGER INFORMATION" },
  { test: "Aircraft Landing Fee", title: "CUSTOMER WISE AIRCRAFT WISE MOVEMENT", kind: "move", names: ["Aircraft Landing Fee", "Aircraft Parking Fee"], what: "LANDING AND PARKING" },
  { test: "Passenger Service Charges", title: "AIRCRAFT WISE PSC DETAILS", kind: "pax", names: ["Passenger Service Charges", "PSCDCAA", "PSCDIWAN"], what: "PASSENGER SERVICE" },
];

export default function DubaiAirportsPaper({ uploads, pairs, from, to }: { uploads: Up[]; pairs: Pair[]; from: string; to: string }) {
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <p className="pp-legend">As Dubai Airports sends it. In each box: <span className="pp-caab">Dubai Airports' figure</span>, under it <span className="pp-h9">the flight log's</span>
        {" "}(priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>
      {uploads.length === 0 && <p className="muted">Upload Dubai Airports' PDF to see it here.</p>}
      {uploads.map((u) => {
        const rows = pairs.filter((p) => p.date >= u.period_from && p.date <= u.period_to && p.date >= from && p.date <= to)
          .sort((a, b) => (a.atd ?? a.ata ?? a.date).localeCompare(b.atd ?? b.ata ?? b.date));
        const item = (p: Pair, names: string[], side: "uploaded" | "system", what: "amount" | "qty") =>
          p.items.filter((i) => names.includes(i.description)).reduce((a, i) => a + n(i[`${side}_${what}` as "uploaded_amount"]), 0);
        const qty1 = (p: Pair, name: string, side: "uploaded" | "system") => n(p.items.find((i) => i.description === name)?.[`${side}_qty` as "uploaded_qty"]);
        const sum = (f: (p: Pair) => number) => rows.reduce((a, p) => a + f(p), 0);
        return (u.invoices ?? []).map((inv) => {
          const rep = REPORTS.find((r) => inv.lines.some(([name]) => name === r.test));
          const lines = inv.lines.map(([name, amount]) => ({ name, inv: Number(amount), sys: sum((p) => item(p, [name], "system", "amount")) }));
          const sub = lines.reduce((a, l) => a + l.inv, 0), subSys = lines.reduce((a, l) => a + l.sys, 0);
          return (
            <div key={`${u.id}-${inv.no}`}>
              <article className="pp-sheet" aria-label={`Dubai Airports tax invoice ${inv.no}`}>
                <div className="mt-taxhead">
                  <div><strong>Dubai Airports Corporation</strong><br />Group Services, Finance Unit, P.O.Box: 2525, Dubai, United Arab Emirates</div>
                  <div style={{ textAlign: "right" }}><strong>Tax Invoice</strong></div>
                </div>
                <div className="mt-taxhead">
                  <div>To:<br />Himalaya Airlines Pvt Ltd<br />P.O. Box 20299<br />Garidhara-2<br />Kathmandu<br />Nepal</div>
                  <table className="pp-meta"><tbody><tr><th>Invoice Number</th><td>{inv.no}</td></tr><tr><th>Invoice Date</th><td>{u.invoice_date || "–"}</td></tr>
                    <tr><th>Invoice Currency</th><td>AED</td></tr></tbody></table>
                </div>
                <table className="pp-table">
                  <thead><tr><th>Particulars</th><th className="num">Quantity</th><th className="num">Unit Price</th><th className="num">Amount</th><th className="num">VAT Rate</th>
                    <th className="num">VAT Amount</th><th className="num">Amount Inclusive of VAT</th></tr></thead>
                  <tbody>{lines.map((l) => (
                    <tr key={l.name}><td>{l.name}</td><td className="num">1</td><Fig inv={l.inv} sys={l.sys} /><Fig inv={l.inv} sys={l.sys} /><td className="num">0%</td>
                      <td className="num">0.00</td><Fig inv={l.inv} sys={l.sys} /></tr>))}
                    <tr className="pp-total"><td colSpan={3} className="num">Subtotal</td><Fig inv={sub} sys={subSys} strong /><td /><td className="num">0.00</td><Fig inv={sub} sys={subSys} strong /></tr>
                  </tbody>
                </table>
                {rep && <p style={{ marginTop: 8 }}>{rep.what} charges at DXB from {dmy(u.period_from)} to {dmy(u.period_to)} as per details attached</p>}
              </article>
              {rep && (
                <article className="pp-sheet pp-wide" aria-label={rep.title}>
                  <div className="pp-sheet-head"><div><strong>DUBAI AIRPORTS-FINANCE UNIT</strong></div><div>Dubai International Airport, Dubai, UAE</div>
                    <div><strong>{rep.title}</strong></div><div>For the Period : {dmy(u.period_from)} To : {dmy(u.period_to)}</div><div>Airline Name : HIM - Himalaya Airlines</div></div>
                  <div style={{ overflowX: "auto" }}>
                    {rep.kind === "pax" && (
                      <table className="pp-table pp-grid mt-table">
                        <thead><tr><th>Sl No</th><th>Serv. No</th><th>Reg.No</th><th>ATD</th><th className="num">Bill. Count.</th><th className="num">Bill. Amt.</th><th className="num">VAT</th><th className="num">Total Amt</th></tr></thead>
                        <tbody>{rows.filter((p) => p.flight_out || item(p, rep.names, "system", "amount")).map((p, i) => (
                          <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                            <td>{i + 1}</td><td>{him(p.flight_out) || p.in_log.join(", ")}{!p.on_invoice ? <div className="pp-note">in the flight log, not billed</div> : !p.in_system ? <div className="pp-note">not in the flight log</div> : null}</td>
                            <td>{p.reg}</td><td>{dm(p.atd)}</td>
                            <Fig inv={p.on_invoice ? qty1(p, rep.names[0], "uploaded") : null} sys={qty1(p, rep.names[0], "system")} money={false} />
                            <Fig inv={p.on_invoice ? item(p, rep.names, "uploaded", "amount") : null} sys={item(p, rep.names, "system", "amount")} />
                            <td className="num">0.00</td>
                            <Fig inv={p.on_invoice ? item(p, rep.names, "uploaded", "amount") : null} sys={item(p, rep.names, "system", "amount")} strong /></tr>))}</tbody>
                        <tfoot><tr><th colSpan={4}>Total PAX :</th>
                          <Fig inv={sum((p) => qty1(p, rep.names[0], "uploaded"))} sys={sum((p) => qty1(p, rep.names[0], "system"))} money={false} />
                          <Fig inv={sum((p) => item(p, rep.names, "uploaded", "amount"))} sys={sum((p) => item(p, rep.names, "system", "amount"))} /><td className="num">0.00</td>
                          <Fig inv={sum((p) => item(p, rep.names, "uploaded", "amount"))} sys={sum((p) => item(p, rep.names, "system", "amount"))} strong /></tr></tfoot>
                      </table>)}
                    {rep.kind === "api" && (
                      <table className="pp-table pp-grid mt-table">
                        <thead><tr><th>Sl No</th><th>Serv. No (arrival / departure)</th><th>Reg.No</th><th>ATA</th><th>ATD</th><th className="num">Bill. Count.</th><th className="num">Bill. Amt.</th><th className="num">VAT</th><th className="num">Total</th></tr></thead>
                        <tbody>{rows.map((p, i) => {
                          const cnt = (side: "uploaded" | "system") => p.items.filter((x) => x.description === "API - Payable to MOF").reduce((a, x) => a + n(x[`${side}_qty` as "uploaded_qty"]), 0);
                          return (
                            <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                              <td>{i + 1}</td><td>{[him(p.flight_in), him(p.flight_out)].filter(Boolean).join(" / ") || p.in_log.join(", ")}</td><td>{p.reg}</td><td>{dm(p.ata)}</td><td>{dm(p.atd)}</td>
                              <Fig inv={p.on_invoice ? cnt("uploaded") : null} sys={cnt("system")} money={false} />
                              <Fig inv={p.on_invoice ? item(p, rep.names, "uploaded", "amount") : null} sys={item(p, rep.names, "system", "amount")} /><td className="num">0.00</td>
                              <Fig inv={p.on_invoice ? item(p, rep.names, "uploaded", "amount") : null} sys={item(p, rep.names, "system", "amount")} strong /></tr>);
                        })}</tbody>
                        <tfoot><tr><th colSpan={5}>Total PAX :</th><td />
                          <Fig inv={sum((p) => item(p, rep.names, "uploaded", "amount"))} sys={sum((p) => item(p, rep.names, "system", "amount"))} /><td className="num">0.00</td>
                          <Fig inv={sum((p) => item(p, rep.names, "uploaded", "amount"))} sys={sum((p) => item(p, rep.names, "system", "amount"))} strong /></tr></tfoot>
                      </table>)}
                    {rep.kind === "move" && (
                      <table className="pp-table pp-grid mt-table">
                        <thead><tr><th>SL #</th><th>Regn.</th><th>Svc.A</th><th>ATA</th><th>Svc.D</th><th>ATD</th><th>P.Usage</th><th className="num">L.Fee</th><th className="num">P.Fee</th><th className="num">SC Fee</th><th className="num">FC Fee</th><th className="num">Total</th></tr></thead>
                        <tbody>{rows.map((p, i) => (
                          <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                            <td>{i + 1}</td><td>{p.reg}</td><td>{him(p.flight_in)}</td><td>{dm(p.ata)}</td><td>{him(p.flight_out) || p.in_log.join(", ")}</td><td>{dm(p.atd)}</td><td>{p.parking_time}</td>
                            <Fig inv={p.on_invoice ? item(p, ["Aircraft Landing Fee"], "uploaded", "amount") : null} sys={item(p, ["Aircraft Landing Fee"], "system", "amount")} />
                            <Fig inv={p.on_invoice ? item(p, ["Aircraft Parking Fee"], "uploaded", "amount") : null} sys={item(p, ["Aircraft Parking Fee"], "system", "amount")} />
                            <Fig inv={p.on_invoice ? item(p, ["SC Fee"], "uploaded", "amount") : null} sys={0} />
                            <Fig inv={p.on_invoice ? item(p, ["FC Fee"], "uploaded", "amount") : null} sys={0} />
                            <Fig inv={p.on_invoice ? item(p, rep.names, "uploaded", "amount") : null} sys={item(p, rep.names, "system", "amount")} strong /></tr>))}</tbody>
                        <tfoot><tr><th colSpan={7}>Total :</th>
                          <Fig inv={sum((p) => item(p, ["Aircraft Landing Fee"], "uploaded", "amount"))} sys={sum((p) => item(p, ["Aircraft Landing Fee"], "system", "amount"))} />
                          <Fig inv={sum((p) => item(p, ["Aircraft Parking Fee"], "uploaded", "amount"))} sys={sum((p) => item(p, ["Aircraft Parking Fee"], "system", "amount"))} />
                          <td className="num">0.00</td><td className="num">0.00</td>
                          <Fig inv={sum((p) => item(p, rep.names, "uploaded", "amount"))} sys={sum((p) => item(p, rep.names, "system", "amount"))} strong /></tr></tfoot>
                      </table>)}
                  </div>
                </article>)}
            </div>);
        });
      })}
    </div>);
}
