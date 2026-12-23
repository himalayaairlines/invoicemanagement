import { Fig, type MatarPair } from "./MatarPaper";

/* Kuala Lumpur, Pos Aviation: the invoices as Pos Aviation sends them (the ground handling invoice and its charge note
   report, the cargo invoice and its cargo handling weight report), with the flight log's figure under each of Pos
   Aviation's and the difference in red. */

type Pair = MatarPair & { flight_in: string; flight_out: string; type: string; sta: string | null; ata: string | null; atd: string | null;
  route: string; suffix: string; serial?: string | null; cargo: { import: string; export: string; total: string; tonnes: string; route: string } | null };
type Inv = { no: string; reference: string; remark: string; date: string; lines: [string, string][]; total: string | null };
type Up = { id: string; invoice_no: string; period_from: string; period_to: string; invoices?: Inv[] };

const n = (v: string | null | undefined) => v === null || v === undefined ? 0 : Number(v);
const DOW = ["7", "1", "2", "3", "4", "5", "6"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (iso: string) => `${iso.slice(8, 10)}-${MON[Number(iso.slice(5, 7)) - 1]}-${iso.slice(0, 4)}`;
const hm = (iso: string | null) => iso ? iso.slice(11, 16) : "";
const GH = "Basic handling charge", CG = "Cargo handling weight";

export default function PosPaper({ uploads, pairs, from, to }: { uploads: Up[]; pairs: Pair[]; from: string; to: string }) {
  const rows = [...pairs].filter((p) => p.date >= from && p.date <= to).sort((a, b) => (a.sta ?? a.date).localeCompare(b.sta ?? b.date));
  const it = (p: Pair, d: string) => p.items.find((i) => i.description === d);
  const sum = (f: (p: Pair) => number) => rows.reduce((a, p) => a + f(p), 0);
  const gh = rows.filter((p) => it(p, GH));
  const cg = rows.filter((p) => it(p, CG));
  const total = (d: string, side: "uploaded_amount" | "system_amount") => sum((p) => n(it(p, d)?.[side]));
  const sysFor = (line: string) => /CARGO/i.test(line) ? total(CG, "system_amount") : total(GH, "system_amount");
  return (
    <div className="pp-wrap" style={{ borderRadius: 12 }}>
      <p className="pp-legend">As Pos Aviation sends it. In each box: <span className="pp-caab">Pos Aviation's figure</span>, under it <span className="pp-h9">the flight log's</span>
        {" "}(priced at the agreement rates), and <span className="pp-diff">the difference</span> in red when they differ.</p>
      {uploads.map((u) => (u.invoices ?? []).map((inv) => {
        const cargo = inv.lines.some(([l]) => /CARGO/i.test(l));
        const invTotal = n(inv.total), sysTotal = inv.lines.reduce((a, [l]) => a + sysFor(l), 0);
        return (
          <div key={`${u.id}-${inv.no}`}>
            <article className="pp-sheet" aria-label={`Pos Aviation invoice ${inv.no}`}>
              <div className="mt-taxhead"><div className="pos-logo">POS Aviation</div><div style={{ fontSize: 16 }}><strong>INVOICE</strong></div><div>Page No. : 1 of 1</div></div>
              <div className="mt-taxhead">
                <div><strong>To: HIMALAYA AIRLINES PVT. LTD</strong><br />Gairidhara - 2, Kathmandu<br />P.O. Box 20299<br />Nepal</div>
                <table className="pp-meta"><tbody>
                  <tr><th>Payment Terms</th><td>: 30 Days</td></tr><tr><th>Document Date</th><td>: {inv.date}</td></tr>
                  <tr><th>Invoice No</th><td>: {inv.no}</td></tr><tr><th>Transaction Currency</th><td>: MYR</td></tr>
                  <tr><th>Document Reference</th><td>: {inv.reference}</td></tr></tbody></table>
              </div>
              <p><strong>REMARKS :</strong> {inv.remark}</p>
              <table className="pp-table">
                <thead><tr><th style={{ width: 50 }}>NO.</th><th>{cargo ? "DESCRIPTION" : "DETAILS OF CHARGES"}</th>{cargo && <th>SST</th>}<th className="num">AMOUNT(MYR)</th></tr></thead>
                <tbody>{inv.lines.map(([l, a], i) => <tr key={l}><td>{i + 1}</td><td>{l}</td>{cargo && <td>0%</td>}<Fig inv={Number(a)} sys={sysFor(l)} /></tr>)}
                  <tr className="pp-total"><td colSpan={cargo ? 3 : 2} className="num">Total Amount :</td><Fig inv={invTotal} sys={sysTotal} strong /></tr>
                  <tr><td colSpan={cargo ? 3 : 2} className="num">SST :</td><td className="num">0.00</td></tr>
                  <tr className="pp-total"><td colSpan={cargo ? 3 : 2} className="num">Total Amount with Tax :</td><Fig inv={invTotal} sys={sysTotal} strong /></tr></tbody>
              </table>
            </article>
            {!cargo ? (
              <article className="pp-sheet pp-wide" aria-label="Charge note report">
                <div className="pos-logo" style={{ fontSize: 18 }}>POS Aviation</div>
                <div><strong>CHARGE NOTE REPORT - Apportionment - KUL</strong><br />Period : {day(u.period_from)} to {day(u.period_to)}<br />Customer : <strong>Himalaya Airlines PVT. LTD</strong></div>
                <div style={{ overflowX: "auto" }}>
                  <table className="pp-table pp-grid mt-table pos-table">
                    <thead><tr><th>#</th><th>Airline</th><th>Flight No</th><th>DOW</th><th>Date</th><th>A/C Type</th><th>STA/STD</th><th>ATA/ATD</th><th>Route</th>
                      <th>Item</th><th>SDN NO</th><th>UOM</th><th className="num">Qty</th><th>Currency</th><th className="num">Rate</th><th className="num">Amount</th></tr></thead>
                    <tbody>{gh.map((p, i) => {
                      const x = it(p, GH)!;
                      return (
                        <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                          <td>{i + 1}</td><td>HIMALAYA AIRLINES</td>
                          <td>{p.on_invoice ? `${p.flight_in}/${p.flight_out.replace(/^H9/, "")}${p.suffix}` : p.in_log.join(", ")}
                            {!p.on_invoice ? <div className="pp-note">in the flight log, not billed</div> : !p.in_system ? <div className="pp-note">not in the flight log</div> : null}</td>
                          <td>{DOW[new Date(p.date + "T00:00:00Z").getUTCDay()]}</td><td>{day(p.date)}</td><td>{p.type}</td>
                          <td>{hm(p.sta)}/{hm(p.std)}</td><td>{hm(p.ata)}/{hm(p.atd)}</td><td>{p.route}</td>
                          <td>GHS727 | BASIC HANDLING CHARGE H9 - NB</td><td>{p.serial ?? ""}</td><td>NO</td>
                          <Fig inv={p.on_invoice ? n(x.uploaded_qty) : null} sys={n(x.system_qty)} money={false} /><td>MYR</td>
                          <Fig inv={p.on_invoice && n(x.uploaded_qty) ? n(x.uploaded_amount) / n(x.uploaded_qty) : null} sys={n(x.system_qty) ? n(x.system_amount) / n(x.system_qty) : 0} />
                          <Fig inv={p.on_invoice ? n(x.uploaded_amount) : null} sys={n(x.system_amount)} strong /></tr>);
                    })}</tbody>
                    <tfoot><tr><th colSpan={15} className="num">TOTAL</th><Fig inv={total(GH, "uploaded_amount")} sys={total(GH, "system_amount")} strong /></tr></tfoot>
                  </table>
                </div>
                <p style={{ textAlign: "right" }}><strong>Total Flights</strong> {gh.filter((p) => p.on_invoice).length}
                  {gh.some((p) => !p.on_invoice) && <span className="pp-legend"> (flight log: {gh.filter((p) => p.in_system).length})</span>}</p>
              </article>
            ) : (
              <article className="pp-sheet pp-wide" aria-label="Cargo handling weight">
                <div className="pp-sheet-head"><div style={{ fontSize: 16 }}>POS AVIATION SDN BHD</div><div>CARGO HANDLING WEIGHT (HIMALAYA AIRLINES-KUL)</div>
                  <div>{Number(u.period_from.slice(8))}/{Number(u.period_from.slice(5, 7))}/{u.period_from.slice(0, 4)} - {Number(u.period_to.slice(8))}/{Number(u.period_to.slice(5, 7))}/{u.period_to.slice(0, 4)}</div></div>
                <div style={{ overflowX: "auto" }}>
                  <table className="pp-table pp-grid mt-table">
                    <thead><tr><th rowSpan={2}>SNO.</th><th colSpan={2} className="pp-group">Flight</th><th rowSpan={2}>Sector</th><th colSpan={5} className="pp-group">Weight</th>
                      <th rowSpan={2} className="num">Chargeable Rate</th><th rowSpan={2} className="num">Chargeable Amount</th></tr>
                      <tr><th>Number</th><th>Date</th><th className="num">Import</th><th className="num">Export</th><th className="num">Mail</th><th className="num">Total</th><th className="num">Tonnes</th></tr></thead>
                    <tbody>{cg.map((p, i) => {
                      const x = it(p, CG)!;
                      return (
                        <tr key={p.key} className={!p.on_invoice || !p.in_system ? "pp-missing" : ""}>
                          <td>{i + 1}</td><td>{(p.flight_in || p.in_log[0] || "").replace(/^H9/, "H9-0")}
                            {!p.on_invoice ? <div className="pp-note">in the flight log, not billed</div> : !p.in_system ? <div className="pp-note">not in the flight log</div> : null}</td>
                          <td>{p.date} 00:00:00</td><td>{p.cargo?.route || p.route}</td>
                          <td className="num">{p.cargo ? Number(p.cargo.import).toLocaleString("en-US", { minimumFractionDigits: 2 }) : ""}</td>
                          <td className="num">{p.cargo ? p.cargo.export : ""}</td><td />
                          <Fig inv={p.on_invoice ? n(x.uploaded_qty) : null} sys={n(x.system_qty)} money={false} />
                          <td className="num">{p.cargo?.tonnes ?? ""}</td><td className="num">0.12</td>
                          <Fig inv={p.on_invoice ? n(x.uploaded_amount) : null} sys={n(x.system_amount)} strong /></tr>);
                    })}</tbody>
                    <tfoot><tr><th colSpan={4}>TOTAL AMOUNT</th><td /><td /><td />
                      <Fig inv={sum((p) => n(it(p, CG)?.uploaded_qty))} sys={sum((p) => n(it(p, CG)?.system_qty))} money={false} /><td /><td />
                      <Fig inv={total(CG, "uploaded_amount")} sys={total(CG, "system_amount")} strong /></tr></tfoot>
                  </table>
                </div>
              </article>)}
          </div>);
      }))}
    </div>);
}
