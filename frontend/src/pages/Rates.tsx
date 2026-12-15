import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { NavLink, Route, Routes, useSearchParams } from "react-router-dom";
import { api, ApiError, money, qs, saveBlob } from "../api";
import { can, Dialog, Empty, ErrorState, Field, Loading, Status, useMe, useToast } from "../ui";

export type Rate = {
  id: string; contract_id: string; service_code: string; service_name: string; unit_rate: string; currency: string;
  effective_from: string; effective_to: string | null; status: string; min_quantity: string | null; round_up: boolean;
  on_quotation: boolean; basis: "UNIT" | "PERCENT"; percent: string | null; percent_of: string[];
  mtow_from_kg: number | null; mtow_to_kg: number | null; quantity_from: string; source_note: string; created_by: string | null; approved_by: string | null;
};
type SheetService = { code: string; name: string; unit: string; section: string; category: string; in_force: Rate[]; drafts: Rate[]; versions: Rate[] };
type SheetContract = {
  id: string; reference: string; vendor: string; invoice_kind: "" | "AIRPORT" | "GROUND_HANDLING"; currency: string; valid_from: string; valid_to: string | null; active: boolean;
  in_force: boolean; tax_name: string; tax_pct: string | null; notes: string; services: SheetService[]; drafts: number;
  adjustments: Adjustment[]; adjustable_services: string[];
};
type Adjustment = { id: string; code: string; label: string; percent: string; condition: string; active: boolean; source_note: string };
const APPLIES: Record<string, string> = {
  ALWAYS: "Every flight", CHARTER: "Type of flt is Charter", VIP: "Type of flt is VIP", ONE_LEG: "One-leg load ticked", PROMO: "GBIA/PKR promotion ticked",
  ATB_NO_LOAD: "ATB without load change", ATB_LOAD: "ATB with load change",
};
type Sheet = { station: { id: string; code: string; name: string }; on: string; contracts: SheetContract[] };
type CatalogueService = { code: string; name: string; unit: string; sgha_section: string; category: string };

export const QUANTITY_FROM: Record<string, string> = {
  "": "The quantity recorded for the service", POB_TOTAL: "All passengers (Nepalese + foreigners)",
  POB_NEPALI: "Nepalese passengers", POB_FOREIGN: "Foreign passengers", CARGO_KG: "Cargo weight (kg)",
  MTOW_T: "Aircraft MTOW (per 1,000 kg or part)",
};
/** Which of the station's invoices a contract is checked against. */
const INVOICE_KIND: Record<string, string> = { AIRPORT: "Airport invoice", GROUND_HANDLING: "Ground handling invoice" };
const PER: Record<string, string> = { POB_TOTAL: "per passenger", POB_NEPALI: "per Nepalese passenger", POB_FOREIGN: "per foreign passenger", CARGO_KG: "per cargo kg", MTOW_T: "per 1,000 kg of MTOW or part" };
const today = () => new Date().toISOString().slice(0, 10);
const kg = (n: number) => n.toLocaleString("en-US");

/** "USD 340.00", "25% of Ground handling", "MTOW 0–50,000 kg: USD 500.00" */
export function describeRate(r: Rate, names: Record<string, string>): string {
  const band = r.mtow_from_kg !== null || r.mtow_to_kg !== null
    ? `MTOW ${kg(r.mtow_from_kg ?? 0)}${r.mtow_to_kg !== null ? `–${kg(r.mtow_to_kg)}` : "+"} kg: ` : "";
  if (r.basis === "PERCENT") {
    const of = r.percent_of.length ? r.percent_of.map((c) => names[c] ?? c).join(" + ") : "all charges above it";
    return `${r.percent}% of ${of}`;
  }
  if (r.on_quotation) return `${band}On quotation`;
  return `${band}${r.currency} ${money(r.unit_rate)}${r.quantity_from ? ` ${PER[r.quantity_from]}` : ""}`;
}
const rules = (r: Rate) => [r.min_quantity ? `minimum ${r.min_quantity}` : "", r.round_up ? "part counts as whole" : ""].filter(Boolean).join(", ");
const period = (r: Rate) => `${r.effective_from}${r.effective_to ? ` to ${r.effective_to}` : " onwards"}`;

export default function Rates() {
  const me = useMe();
  return (
    <>
      <div className="page-head">
        <h1>Rates and costs</h1>
        <nav className="tabs" aria-label="Rates sections" style={{ background: "none", padding: 0 }}>
          <NavLink to="/rates" end>Rate sheet</NavLink>
          {can(me, "costs.view") && <NavLink to="/rates/costs">Flight costs</NavLink>}
        </nav>
      </div>
      <Routes>
        <Route index element={<RateSheet />} />
        <Route path="costs" element={<Costs />} />
      </Routes>
    </>
  );
}

function StationAndDate({ label }: { label: string }) {
  const me = useMe();
  const [params, setParams] = useSearchParams();
  const station = params.get("station") ?? me.stations[0]?.id ?? "";
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };
  return (
    <div className="toolbar">
      <div className="filter"><label htmlFor="rs-station">Station</label>
        <select id="rs-station" value={station} onChange={(e) => set("station", e.target.value)}>
          {me.stations.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name}</option>)}
        </select></div>
      <div className="filter"><label htmlFor="rs-on">{label}</label>
        <input id="rs-on" type="date" value={params.get("on") ?? today()} onChange={(e) => set("on", e.target.value)} /></div>
    </div>
  );
}

function RateSheet() {
  const me = useMe();
  const qc = useQueryClient();
  const toast = useToast();
  const [params] = useSearchParams();
  const station = params.get("station") ?? me.stations[0]?.id ?? "";
  const on = params.get("on") ?? today();
  const manage = can(me, "rates.manage");
  const key = ["ratesheet", station, on];
  const sheet = useQuery({ queryKey: key, queryFn: () => api.get<Sheet>("/ratesheet" + qs({ station_id: station, on })), enabled: !!station });
  const [editing, setEditing] = useState<{ contract: SheetContract; rate?: Rate; service?: string } | null>(null);
  const [taxFor, setTaxFor] = useState<SheetContract | null>(null);
  const [adjusting, setAdjusting] = useState<Adjustment | null>(null);
  const reload = () => qc.invalidateQueries({ queryKey: ["ratesheet"] });
  const act = async (path: string, done: string) => {
    try { await api.post(path); toast(done); reload(); } catch (e) { toast((e as Error).message, "bad"); }
  };

  return (
    <>
      <p className="guide">
        {manage
          ? <>Fix each station's rates as per its contract. A new or changed rate is a draft until <strong>another person</strong> in the contract team approves it; only approved rates are used to work out the cost of flights.</>
          : <>The rates in force at the station, as fixed by the contract team. The cost of each flight is worked out from them.</>}
      </p>
      <StationAndDate label="Rates in force on" />
      {!station ? <Empty title="No station" /> : sheet.isPending ? <Loading /> : sheet.isError ? <ErrorState error={sheet.error} onRetry={() => sheet.refetch()} /> : (
        sheet.data.contracts.length === 0
          ? <Empty title={`No contract for ${sheet.data.station.code} yet`} hint={manage ? "Ask an administrator to enter the contract, or load a prepared station list under Administration, Contracts." : undefined} />
          : sheet.data.contracts.map((c, i) => {
            const names = Object.fromEntries(c.services.map((s) => [s.code, s.name]));
            const invoices = sheet.data.contracts.filter((x) => x.invoice_kind).length;
            const short = c.vendor === "Qatar Aviation Services" ? " (QAS)" : "";
            return (
              <section key={c.id} className="panel panel-pad" style={{ marginBottom: 12 }} aria-label={`Rates of ${c.reference}`}>
                <div className="toolbar" style={{ justifyContent: "space-between" }}>
                  <div>
                    {c.invoice_kind
                      ? <h2 style={{ margin: 0 }}>{invoices > 1 ? `${i + 1}. ` : ""}{INVOICE_KIND[c.invoice_kind]}: {c.vendor}{short} <span className="muted">{c.reference}</span></h2>
                      : <h2 style={{ margin: 0 }}>{c.vendor} <span className="muted">{c.reference}</span></h2>}
                    <div className="muted">
                      {c.currency}, valid {c.valid_from}{c.valid_to ? ` to ${c.valid_to}` : " onwards"}
                      {!c.in_force && <strong style={{ color: "var(--warn)" }}> (not in force on {on})</strong>}
                      {" · "}{c.tax_pct ? `${c.tax_name} ${c.tax_pct}% added on the total` : "No tax added"}
                    </div>
                  </div>
                  {manage && (
                    <div className="toolbar">
                      <button className="btn" onClick={() => setTaxFor(c)}>Set tax</button>
                      {c.drafts > 0 && <button className="btn" onClick={() => act(`/admin/contracts/${c.id}/approve-drafts`, "Drafts approved where you are not the one who entered them.")}>Approve all drafts ({c.drafts})</button>}
                      <button className="btn btn-primary" onClick={() => setEditing({ contract: c })}>Add a rate</button>
                    </div>
                  )}
                </div>
                {c.services.length === 0 ? <Empty title="No rates in this contract yet" /> : (
                  <div className="table-wrap">
                    <table className="grid" aria-label={`Rate sheet ${c.reference}`}>
                      <thead><tr><th>Section</th><th>Service</th><th>Unit</th><th>Rate in force on {on}</th><th>Charging rules</th><th>Waiting for approval</th>{manage && <th><span className="sr-only">Actions</span></th>}</tr></thead>
                      <tbody>
                        {c.services.map((s) => (
                          <tr key={s.code}>
                            <td>{s.section}</td>
                            <td style={{ whiteSpace: "normal" }}><strong>{s.name}</strong></td>
                            <td>{s.unit}</td>
                            <td data-testid={`rate-${s.code}`}>{s.in_force.length
                              ? s.in_force.map((r) => <div key={r.id}>{describeRate(r, names)} <span className="muted">from {r.effective_from}</span></div>)
                              : <span className="muted">No approved rate</span>}</td>
                            <td>{s.in_force.map((r) => rules(r)).filter(Boolean).join("; ")}</td>
                            <td style={{ whiteSpace: "normal" }}>{s.drafts.map((r) => (
                              <div key={r.id} className="draft-rate">
                                {describeRate(r, names)}, {period(r)} <span className="muted">entered by {r.created_by ?? "loader"}</span>
                                {manage && <span className="toolbar" style={{ display: "inline-flex", marginLeft: 6 }}>
                                  <button className="btn btn-quiet" onClick={() => act(`/admin/rate-versions/${r.id}/approve`, "Rate approved.")}>Approve</button>
                                  <button className="btn btn-quiet" onClick={() => setEditing({ contract: c, rate: r })}>Edit</button>
                                  <button className="btn btn-quiet" onClick={() => act(`/admin/rate-versions/${r.id}/retire`, "Draft withdrawn.")}>Withdraw</button>
                                </span>}
                              </div>
                            ))}</td>
                            {manage && <td><button className="btn" onClick={() => setEditing({ contract: c, service: s.code })}>New rate</button></td>}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {c.adjustments.length > 0 && (
                  <div style={{ marginTop: 12 }}>
                    <h3 style={{ margin: "0 0 4px" }}>Adjustments to {c.adjustable_services.join(", ") || "the handling charge"}</h3>
                    <p className="muted" style={{ margin: "0 0 6px" }}>The percentages that apply to a flight are added together on the base rate
                      (for example a charter: −10% + 30% = +20%). An air turn back then adds its percentage of that adjusted rate.</p>
                    <table className="grid" aria-label={`Adjustments of ${c.reference}`}>
                      <thead><tr><th>Adjustment</th><th>Applies when</th><th className="num">Percent</th><th>In use</th>{manage && <th><span className="sr-only">Actions</span></th>}</tr></thead>
                      <tbody>
                        {c.adjustments.map((a) => (
                          <tr key={a.id}>
                            <td style={{ whiteSpace: "normal" }}>{a.label}</td><td>{APPLIES[a.condition] ?? a.condition}</td>
                            <td className="num" data-testid={`adj-${a.code}`}>{Number(a.percent) > 0 ? "+" : ""}{a.percent}%</td>
                            <td>{a.active ? "Yes" : <span className="muted">No</span>}</td>
                            {manage && <td><button className="btn btn-quiet" onClick={() => setAdjusting(a)}>Change</button></td>}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            );
          })
      )}
      {adjusting && <AdjustmentDialog adjustment={adjusting} onClose={() => setAdjusting(null)} onSaved={() => { toast("Adjustment saved."); reload(); }} />}
      {editing && <RateDialog {...editing} onClose={() => setEditing(null)} onSaved={(msg) => { toast(msg); reload(); }} />}
      {taxFor && <TaxDialog contract={taxFor} onClose={() => setTaxFor(null)} onSaved={() => { toast("Tax saved."); reload(); }} />}
    </>
  );
}

function AdjustmentDialog({ adjustment, onClose, onSaved }: { adjustment: Adjustment; onClose: () => void; onSaved: () => void }) {
  const [percent, setPercent] = useState(adjustment.percent);
  const [active, setActive] = useState(adjustment.active);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  return (
    <Dialog title={`Change: ${adjustment.label}`} onClose={onClose}>
      <form onSubmit={async (e) => {
        e.preventDefault();
        if (reason.trim().length < 3) { setError("Say why it changes; the reason is kept in the audit history."); return; }
        try { await api.patch(`/admin/rate-adjustments/${adjustment.id}`, { percent, active, reason: reason.trim() }); onSaved(); onClose(); }
        catch (err) { setError((err as Error).message); }
      }}>
        <div className="field"><label htmlFor="adj-pct">Percent of the base rate (negative for a discount)</label>
          <input id="adj-pct" inputMode="decimal" value={percent} onChange={(e) => setPercent(e.target.value)} /></div>
        <div className="field"><label style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} style={{ minHeight: 0 }} />In use at this station</label></div>
        <div className="field"><label htmlFor="adj-why">Reason</label>
          <input id="adj-why" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
        {error && <p className="field-error" role="alert">{error}</p>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary">Save</button></div>
      </form>
    </Dialog>
  );
}

function TaxDialog({ contract, onClose, onSaved }: { contract: SheetContract; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(contract.tax_name || "VAT");
  const [pct, setPct] = useState(contract.tax_pct ?? "");
  const [error, setError] = useState("");
  return (
    <Dialog title={`Tax on ${contract.reference}`} onClose={onClose}>
      <form onSubmit={async (e) => {
        e.preventDefault(); setError("");
        try { await api.patch(`/admin/contracts/${contract.id}`, { tax_name: name, tax_pct: pct === "" ? null : pct }); onSaved(); onClose(); }
        catch (err) { setError((err as Error).message); }
      }}>
        <Field label="Tax name">{(p) => <input {...p} value={name} maxLength={20} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Percent added on the flight total" hint="For example 13 for VAT 13%. Leave empty when no tax is added.">
          {(p) => <input {...p} inputMode="decimal" value={pct} onChange={(e) => setPct(e.target.value)} />}</Field>
        {error && <div className="notice notice-bad" role="alert">{error}</div>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary">Save tax</button></div>
      </form>
    </Dialog>
  );
}

function RateDialog({ contract, rate, service, onClose, onSaved }: {
  contract: SheetContract; rate?: Rate; service?: string; onClose: () => void; onSaved: (msg: string) => void;
}) {
  const catalogue = useQuery({ queryKey: ["catalogue"], queryFn: () => api.get<CatalogueService[]>("/admin/service-types") });
  const [v, setV] = useState({
    service_code: rate?.service_code ?? service ?? "", basis: rate?.basis ?? "UNIT", unit_rate: rate?.unit_rate ?? "",
    percent: rate?.percent ?? "", percent_of: rate?.percent_of ?? [] as string[],
    mtow_from_kg: rate?.mtow_from_kg?.toString() ?? "", mtow_to_kg: rate?.mtow_to_kg?.toString() ?? "",
    quantity_from: rate?.quantity_from ?? "",
    min_quantity: rate?.min_quantity ?? "", round_up: rate?.round_up ?? false, on_quotation: rate?.on_quotation ?? false,
    effective_from: rate?.effective_from ?? today(), effective_to: rate?.effective_to ?? "", source_note: rate?.source_note ?? "",
  });
  const [newService, setNewService] = useState({ code: "", name: "", unit: "", sgha_section: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: string, val: unknown) => setV((x) => ({ ...x, [k]: val }));
  const creatingService = v.service_code === "__new";
  const unitServices = contract.services.filter((s) => s.code !== v.service_code && (s.in_force.concat(s.drafts)).some((r) => r.basis === "UNIT"));
  const groups = [...new Set((catalogue.data ?? []).map((s) => s.category))];

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError("");
    try {
      let code = v.service_code;
      if (creatingService) {
        code = newService.code.trim().toUpperCase();
        await api.post("/admin/service-types", { ...newService, code, category: contract.services[0]?.category || "General" });
      }
      const num = (x: string) => (x === "" ? null : x);
      const body = {
        basis: v.basis, unit_rate: v.basis === "PERCENT" || v.on_quotation ? "0" : v.unit_rate || "0",
        percent: v.basis === "PERCENT" ? v.percent : null, percent_of: v.basis === "PERCENT" ? v.percent_of : [],
        quantity_from: v.basis === "UNIT" ? v.quantity_from : "",
        mtow_from_kg: v.basis === "UNIT" ? num(v.mtow_from_kg) : null, mtow_to_kg: v.basis === "UNIT" ? num(v.mtow_to_kg) : null,
        min_quantity: v.basis === "UNIT" ? num(v.min_quantity) : null, round_up: v.basis === "UNIT" && v.round_up,
        on_quotation: v.basis === "UNIT" && v.on_quotation, effective_from: v.effective_from, effective_to: num(v.effective_to),
        source_note: v.source_note,
      };
      if (rate) await api.patch(`/admin/rate-versions/${rate.id}`, body);
      else await api.post("/admin/rate-versions", { ...body, contract_id: contract.id, service_code: code });
      onSaved(rate ? "Draft rate corrected. Another person approves it." : "Rate entered as a draft. Another person in the contract team approves it.");
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message); setBusy(false);
    }
  };

  return (
    <Dialog title={rate ? `Correct draft rate: ${rate.service_name}` : `New rate for ${contract.reference}`} onClose={onClose} wide>
      <form onSubmit={submit} className="rate-form">
        <Field label="Service">{(p) => (
          <select {...p} required value={v.service_code} disabled={!!rate || !!service} onChange={(e) => set("service_code", e.target.value)}>
            <option value="">Choose a service</option>
            {groups.map((g) => <optgroup key={g} label={g}>{(catalogue.data ?? []).filter((s) => s.category === g).map((s) =>
              <option key={s.code} value={s.code}>{s.sgha_section ? `${s.sgha_section}  ` : ""}{s.name} ({s.unit})</option>)}</optgroup>)}
            <option value="__new">+ A service not in the list…</option>
          </select>)}</Field>
        {creatingService && (
          <div className="rate-grid">
            <Field label="Service code" hint="Capitals, digits and _ only, e.g. KTM_GPU">{(p) => <input {...p} required value={newService.code} onChange={(e) => setNewService({ ...newService, code: e.target.value.toUpperCase() })} />}</Field>
            <Field label="Service name">{(p) => <input {...p} required value={newService.name} onChange={(e) => setNewService({ ...newService, name: e.target.value })} />}</Field>
            <Field label="Unit" hint="For example per hour">{(p) => <input {...p} required value={newService.unit} onChange={(e) => setNewService({ ...newService, unit: e.target.value })} />}</Field>
            <Field label="Section in the contract">{(p) => <input {...p} value={newService.sgha_section} onChange={(e) => setNewService({ ...newService, sgha_section: e.target.value })} />}</Field>
          </div>
        )}
        <fieldset className="note-details"><legend>How it is charged</legend>
          <label><input type="radio" name="basis" checked={v.basis === "UNIT"} onChange={() => set("basis", "UNIT")} style={{ minHeight: 0 }} /> Per unit of the quantity used</label>
          <label><input type="radio" name="basis" checked={v.basis === "PERCENT"} onChange={() => set("basis", "PERCENT")} style={{ minHeight: 0 }} /> Percentage of other charges</label>
        </fieldset>
        {v.basis === "UNIT" ? (
          <div className="rate-grid">
            <Field label={`Rate (${contract.currency})`} hint="Per unit of the service">{(p) => <input {...p} inputMode="decimal" required={!v.on_quotation} disabled={v.on_quotation} value={v.on_quotation ? "" : v.unit_rate} onChange={(e) => set("unit_rate", e.target.value)} />}</Field>
            <Field label="Quantity charged" hint="Passenger Service Charge and Tourism Service Fee use the passengers by nationality">{(p) => (
              <select {...p} value={v.quantity_from} onChange={(e) => set("quantity_from", e.target.value)}>
                {Object.entries(QUANTITY_FROM).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>)}</Field>
            <Field label="Minimum quantity charged" hint="Optional, e.g. 1 for minimum one hour">{(p) => <input {...p} inputMode="decimal" value={v.min_quantity} onChange={(e) => set("min_quantity", e.target.value)} />}</Field>
            <Field label="MTOW from (kg)" hint="Only for a rate that depends on aircraft weight">{(p) => <input {...p} inputMode="numeric" value={v.mtow_from_kg} onChange={(e) => set("mtow_from_kg", e.target.value.replace(/\D/g, ""))} />}</Field>
            <Field label="MTOW to (kg)">{(p) => <input {...p} inputMode="numeric" value={v.mtow_to_kg} onChange={(e) => set("mtow_to_kg", e.target.value.replace(/\D/g, ""))} />}</Field>
            <label><input type="checkbox" checked={v.round_up} onChange={(e) => set("round_up", e.target.checked)} style={{ minHeight: 0 }} /> Part of a unit counts as a whole unit ("or part thereof")</label>
            <label><input type="checkbox" checked={v.on_quotation} onChange={(e) => set("on_quotation", e.target.checked)} style={{ minHeight: 0 }} /> On quotation (no fixed rate)</label>
          </div>
        ) : (
          <div className="rate-grid">
            <Field label="Percent" hint="Negative for a discount, e.g. -5">{(p) => <input {...p} inputMode="decimal" required value={v.percent} onChange={(e) => set("percent", e.target.value)} />}</Field>
            <fieldset className="note-details" style={{ gridColumn: "1 / -1" }}><legend>Percentage of</legend>
              {unitServices.length === 0 && <span className="muted">No per-unit services in this contract yet.</span>}
              {unitServices.map((s) => (
                <label key={s.code}><input type="checkbox" style={{ minHeight: 0 }} checked={v.percent_of.includes(s.code)}
                  onChange={(e) => set("percent_of", e.target.checked ? [...v.percent_of, s.code] : v.percent_of.filter((c) => c !== s.code))} /> {s.name}</label>
              ))}
              <span className="muted" style={{ flexBasis: "100%" }}>Tick none to take the percentage of all charges worked out before it on the flight.</span>
            </fieldset>
          </div>
        )}
        <div className="rate-grid">
          <Field label="Effective from">{(p) => <input {...p} type="date" required value={v.effective_from} onChange={(e) => set("effective_from", e.target.value)} />}</Field>
          <Field label="Effective to" hint="Leave empty if open-ended. After this date the rate keeps being used until a newer rate is entered; a newer rate from an earlier date re-prices those flights.">{(p) => <input {...p} type="date" value={v.effective_to} onChange={(e) => set("effective_to", e.target.value)} />}</Field>
          <Field label="Source" hint="Contract clause or document, e.g. Annex B 2.1">{(p) => <input {...p} maxLength={200} value={v.source_note} onChange={(e) => set("source_note", e.target.value)} />}</Field>
        </div>
        {error && <div className="notice notice-bad" role="alert">{error}</div>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : rate ? "Save correction" : "Enter rate as draft"}</button></div>
      </form>
    </Dialog>
  );
}

type CostLine = { service_code: string; service: string; quantity: string; chargeable: string; basis: string; rate: string | null;
  of?: string; base?: string; band: string; amount: string; adjustments?: { label: string; percent: string }[];
  unit_price?: string; typed?: boolean; worked_out?: string | null; draft?: boolean;
  /** The last rate, which ended on this date, used because no newer rate has been entered yet. */
  carried_from?: string;
  /** VAT worked out on other charges (Dhaka E5): shown under the gross total. */
  vat?: boolean };
export type FlightCost = {
  complete: boolean; problems: { service: string; problem: string }[]; uses_draft_rates?: boolean; uses_carried_rates?: boolean; total?: string;
  by_contract: { contract: string; vendor: string; currency: string; tax_name: string; tax_pct: string | null; lines: CostLine[]; subtotal: string; tax: string; total: string;
    gross?: string; vat?: string }[];
};

/** The cost of one flight as per contract, as shown in the service sheet and the cost report. */
export function CostTable({ cost }: { cost: FlightCost }) {
  return (
    <>
      {cost.by_contract.map((g) => {
        const vatLines = g.lines.filter((l) => l.vat);
        const row = (l: CostLine) => (
              <tr key={l.service_code}>
                <td style={{ whiteSpace: "normal" }}>{l.service}{l.band && <span className="muted"> ({l.band})</span>}</td>
                <td className="num">{l.vat ? "" : l.quantity}</td>
                <td className="num">{l.basis === "UNIT" && l.chargeable !== l.quantity ? l.chargeable : ""}</td>
                <td style={{ whiteSpace: "normal" }}>
                  {l.rate === null ? <span className="muted">no rate</span>
                    : l.basis === "PERCENT" ? `${l.rate}% of ${l.of} (${money(l.base)})` : money(l.rate)}
                  {l.adjustments && l.adjustments.length > 0 && (
                    <span className="muted"> {l.adjustments.map((a) => `${Number(a.percent) > 0 ? "+" : ""}${a.percent}% ${a.label}`).join(", ")} = {money(l.unit_price)}</span>)}
                  {l.draft && <span className="status status-warn" style={{ marginLeft: 6 }} title="The contract team has not approved this rate yet">draft rate</span>}
                </td>
                <td className="num">{money(l.amount)}{l.typed && <div className="muted" style={{ fontSize: 12 }}>typed{l.worked_out ? `; rate gives ${money(l.worked_out)}` : ""}</div>}</td>
              </tr>);
        return (
        <table key={g.contract} className="grid cost-table" aria-label={`Cost as per ${g.contract}`}>
          <thead><tr><th>Service</th><th className="num">Quantity</th><th className="num">Charged</th><th>Rate</th><th className="num">Amount ({g.currency})</th></tr></thead>
          <tbody>
            {g.lines.filter((l) => !l.vat).map(row)}
            {vatLines.length > 0 ? <>
              {/* VAT worked out on the charges above (Dhaka E5): gross total, VAT, total amount. */}
              <tr className="total"><td colSpan={4}>Gross total</td><td className="num" data-testid="cost-gross">{money(g.gross)}</td></tr>
              {vatLines.map(row)}
              <tr className="total"><td colSpan={4}>VAT</td><td className="num" data-testid="cost-vat">{money(g.vat)}</td></tr>
              <tr className="total"><td colSpan={4}><strong>Total amount, {g.vendor}</strong></td><td className="num" data-testid="cost-total"><strong>{g.currency} {money(g.total)}</strong></td></tr>
            </> : <>
              <tr className="total"><td colSpan={4}>Subtotal</td><td className="num">{money(g.subtotal)}</td></tr>
              {g.tax_pct && <tr><td colSpan={4}>{g.tax_name} {g.tax_pct}%</td><td className="num">{money(g.tax)}</td></tr>}
              <tr className="total"><td colSpan={4}><strong>Total, {g.vendor}</strong></td><td className="num" data-testid="cost-total"><strong>{g.currency} {money(g.total)}</strong></td></tr>
            </>}
          </tbody>
        </table>
        );
      })}
      {cost.problems.length > 0 && (
        <div className="notice" role="status"><strong>Not included in the total:</strong>{" "}
          {cost.problems.map((p) => `${p.service} (${p.problem})`).join("; ")}.</div>
      )}
    </>
  );
}

type CostReport = {
  station: string; flights: { id: string; operating_date: string; flight_number: string; movement: string; status: string;
    amounts: { currency: string; contract: string; subtotal: string; tax: string; total: string }[]; problems: { service: string; problem: string }[] }[];
  totals: { currency: string; subtotal: string; tax: string; total: string }[]; flights_with_problems: number;
};

/** One subtotal, tax and total per currency for a flight (several contracts may share a currency). */
function byCurrency(amounts: { currency: string; subtotal: string; tax: string; total: string }[]) {
  const out: Record<string, { currency: string; subtotal: string; tax: string; total: string }> = {};
  for (const a of amounts) {
    const t = out[a.currency] ?? { currency: a.currency, subtotal: "0", tax: "0", total: "0" };
    const add = (x: string, y: string) => (Math.round((Number(x) + Number(y)) * 100) / 100).toFixed(2);
    out[a.currency] = { currency: a.currency, subtotal: add(t.subtotal, a.subtotal), tax: add(t.tax, a.tax), total: add(t.total, a.total) };
  }
  return Object.values(out);
}

function Costs() {
  const me = useMe();
  const [params, setParams] = useSearchParams();
  const station = params.get("station") ?? me.stations[0]?.id ?? "";
  const first = today().slice(0, 8) + "01";
  const from = params.get("from") ?? first;
  const to = params.get("to") ?? today();
  const verifiedOnly = params.get("all") !== "1";
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };
  const query = { station_id: station, date_from: from, date_to: to, verified_only: verifiedOnly ? "true" : "false" };
  const report = useQuery({ queryKey: ["costs", query], queryFn: () => api.get<CostReport>("/costs" + qs(query)), enabled: !!station });
  const [open, setOpen] = useState<string | null>(null);
  const toast = useToast();
  if (!can(me, "costs.view")) return <Empty title="You cannot see costs" />;
  return (
    <>
      <p className="guide">The actual cost of each flight as per contract: the services verified at the station, priced with the approved rates in force on the day. Totals are kept per currency.</p>
      <div className="toolbar">
        <div className="filter"><label htmlFor="c-station">Station</label>
          <select id="c-station" value={station} onChange={(e) => set("station", e.target.value)}>
            {me.stations.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name}</option>)}</select></div>
        <div className="filter"><label htmlFor="c-from">From</label><input id="c-from" type="date" value={from} onChange={(e) => set("from", e.target.value)} /></div>
        <div className="filter"><label htmlFor="c-to">To</label><input id="c-to" type="date" value={to} onChange={(e) => set("to", e.target.value)} /></div>
        <label><input type="checkbox" checked={verifiedOnly} onChange={(e) => set("all", e.target.checked ? "" : "1")} style={{ minHeight: 0 }} /> Verified flights only</label>
        <button className="btn" onClick={() => saveBlob("/costs/export" + qs(query), `costs-${from}-${to}.xlsx`).catch((e) => toast(e.message, "bad"))}>Export Excel</button>
      </div>
      {report.isPending ? <Loading /> : report.isError ? <ErrorState error={report.error} onRetry={() => report.refetch()} /> : (
        report.data.flights.length === 0 ? <Empty title="No flights in this period" hint={verifiedOnly ? "Untick 'Verified flights only' to include flights not yet verified." : undefined} /> : (
          <>
            <div className="cost-totals" aria-label="Totals per currency">
              {report.data.totals.map((t) => (
                <div key={t.currency} className="panel panel-pad"><div className="muted">Total {t.currency}</div>
                  <div className="big" data-testid={`total-${t.currency}`}>{money(t.total)}</div>
                  <div className="muted">{money(t.subtotal)} + tax {money(t.tax)}</div></div>
              ))}
              {report.data.flights_with_problems > 0 && <div className="notice" role="status">{report.data.flights_with_problems} flight(s) have services that could not be priced; open them to see why.</div>}
            </div>
            <div className="table-wrap">
              <table className="grid" aria-label="Flight costs">
                <thead><tr><th>Date</th><th>Flight</th><th>Movement</th><th>Status</th><th className="num">Subtotal</th><th className="num">Tax</th><th className="num">Total</th><th>Not priced</th></tr></thead>
                <tbody>
                  {report.data.flights.map((f) => {
                    const per = byCurrency(f.amounts);
                    return (
                    <Fragment key={f.id}>
                      <tr className="clickable" onClick={() => setOpen(open === f.id ? null : f.id)}>
                        <td>{f.operating_date}</td><td><button className="link" aria-expanded={open === f.id}>{f.flight_number}</button></td>
                        <td>{f.movement === "ARR" ? "Arrival" : "Departure"}</td>
                        <td><Status value={f.status === "VERIFIED" ? "FLIGHT_VERIFIED" : f.status} /></td>
                        <td className="num">{per.map((a) => `${a.currency} ${money(a.subtotal)}`).join(", ") || "—"}</td>
                        <td className="num">{per.map((a) => money(a.tax)).join(", ") || "—"}</td>
                        <td className="num"><strong>{per.map((a) => `${a.currency} ${money(a.total)}`).join(", ") || "—"}</strong></td>
                        <td>{f.problems.length ? <span style={{ color: "var(--warn)" }}>{f.problems.length} service(s)</span> : ""}</td>
                      </tr>
                      {open === f.id && <tr><td colSpan={8}><FlightCostView id={f.id} /></td></tr>}
                    </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        ))}
    </>
  );
}

export function FlightCostView({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["flight-cost", id], queryFn: () => api.get<FlightCost>(`/flight-logs/${id}/cost`) });
  if (q.isPending) return <Loading label="Working out the cost" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data.by_contract.length && !q.data.problems.length) return <p className="muted">No services recorded, so no cost.</p>;
  return <CostTable cost={q.data} />;
}
