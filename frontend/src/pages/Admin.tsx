import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { ReactNode, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useSearchParams } from "react-router-dom";
import { api, qs, utcStamp } from "../api";
import type { Page, ServiceType } from "../types";
import { Dialog, Empty, ErrorState, Field, Loading, Pager, Status, useMe, useToast } from "../ui";

type Opt = { value: string; label: string };
type FieldDef = { name: string; label: string; type?: "text" | "date" | "select" | "password"; options?: Opt[]; required?: boolean; hint?: string; upper?: boolean };
type Column<T> = { head: string; cell: (row: T) => ReactNode; num?: boolean };

function useSearch(): [string, string, (v: string) => void] {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [draft, setDraft] = useState(q);
  useEffect(() => {
    const t = setTimeout(() => { if (draft !== q) { const n = new URLSearchParams(params); if (draft) n.set("q", draft); else n.delete("q"); n.delete("page"); setParams(n, { replace: true }); } }, 250);
    return () => clearTimeout(t);
  }, [draft]); // eslint-disable-line react-hooks/exhaustive-deps
  return [q, draft, setDraft];
}

function FormDialog({ title, fields, initial, submitLabel, onSubmit, onClose }: {
  title: string; fields: FieldDef[]; initial?: Record<string, string>; submitLabel: string;
  onSubmit: (values: Record<string, string>) => Promise<unknown>; onClose: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(initial ?? {});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={async (e) => {
        e.preventDefault(); setBusy(true); setError("");
        try { await onSubmit(values); onClose(); } catch (err) { setError((err as Error).message); setBusy(false); }
      }}>
        {fields.map((f) => (
          <Field key={f.name} label={f.label} hint={f.hint}>
            {(p) => f.type === "select" ? (
              <select {...p} required={f.required} value={values[f.name] ?? ""} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}>
                <option value="">Select</option>{f.options?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            ) : (
              <input {...p} type={f.type ?? "text"} required={f.required} value={values[f.name] ?? ""} autoComplete={f.type === "password" ? "new-password" : "off"}
                     onChange={(e) => setValues({ ...values, [f.name]: f.upper ? e.target.value.toUpperCase() : e.target.value })} />
            )}
          </Field>
        ))}
        {error && <div className="notice notice-bad" role="alert">{error}</div>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : submitLabel}</button></div>
      </form>
    </Dialog>
  );
}

function Section<T extends { id: string }>({ title, noun, path, columns, createFields, toBody, actions, extraParams, filters }: {
  title: string; noun: string; path: string; columns: Column<T>[]; createFields?: FieldDef[];
  toBody?: (v: Record<string, string>) => unknown; actions?: (row: T, reload: () => void) => ReactNode;
  extraParams?: Record<string, string>; filters?: ReactNode;
}) {
  const [q, draft, setDraft] = useSearch();
  const qc = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const key = ["admin", path, q, extraParams];
  const list = useQuery({ queryKey: key, queryFn: () => api.get<T[]>(path + qs({ q, ...extraParams })), placeholderData: keepPreviousData });
  const reload = () => qc.invalidateQueries({ queryKey: ["admin", path] });
  return (
    <div className="panel">
      <div className="filters">
        <div className="filter"><label htmlFor="admin-q">Search {title.toLowerCase()}</label>
          <input id="admin-q" type="search" value={draft} onChange={(e) => setDraft(e.target.value)} style={{ width: 240 }} /></div>
        {filters}
        <span className="muted" role="status" style={{ marginLeft: "auto" }}>{list.data ? `${list.data.length} shown` : ""}</span>
        {createFields && <button className="btn btn-primary" onClick={() => setCreating(true)}>Add {noun}</button>}
      </div>
      {list.isPending ? <Loading label={`Loading ${title.toLowerCase()}`} /> : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} />
        : list.data.length === 0 ? <Empty title={q ? `No ${title.toLowerCase()} match “${q}”` : `No ${title.toLowerCase()} yet`} hint={q ? "Check the spelling or clear the search." : undefined} /> : (
          <div className="table-wrap">
            <table className="grid" aria-label={title}>
              <thead><tr>{columns.map((c) => <th key={c.head} className={c.num ? "num" : ""}>{c.head}</th>)}{actions && <th><span className="sr-only">Actions</span></th>}</tr></thead>
              <tbody>{list.data.map((row) => (
                <tr key={row.id}>{columns.map((c) => <td key={c.head} className={c.num ? "num" : ""}>{c.cell(row)}</td>)}{actions && <td>{actions(row, reload)}</td>}</tr>
              ))}</tbody>
            </table>
          </div>
        )}
      {creating && createFields && (
        <FormDialog title={`Add ${noun}`} fields={createFields} submitLabel={`Add ${noun}`} onClose={() => setCreating(false)}
                    onSubmit={async (v) => { await api.post(path, toBody ? toBody(v) : v); reload(); toast(`${noun[0].toUpperCase()}${noun.slice(1)} added.`); }} />
      )}
    </div>
  );
}

const activeCell = (r: { active: boolean }) => <Status value={r.active ? "ACTIVE" : "INACTIVE"} />;
function Toggle({ path, row, reload }: { path: string; row: { id: string; active: boolean }; reload: () => void }) {
  const toast = useToast();
  return <button className="btn btn-quiet" onClick={() => api.patch(`${path}/${row.id}`, { active: !row.active }).then(reload).catch((e) => toast(e.message, "bad"))}>{row.active ? "Deactivate" : "Activate"}</button>;
}

type StationRow = { id: string; code: string; name: string; timezone: string; active: boolean; record_times: boolean; is_demo: boolean };
type AircraftRow = { id: string; registration: string; aircraft_type: string; active: boolean; mtow_kg: number | null };
type VendorRow = { id: string; code: string; name: string; active: boolean };
type ContractRow = { id: string; reference: string; vendor: string; station: string; currency: string; valid_from: string; valid_to: string | null; active: boolean;
                     payment_terms_days: number | null; escalation_min_pct: string | null; notes: string;
                     guarantee_until?: string | null; guarantee_note?: string };
type ServiceRow = { id: string; code: string; name: string; unit: string; sgha_section: string; category: string; common: boolean; aircraft_types: string | null };
type RateRow = { id: string; contract: string; vendor: string; station: string; currency: string; service_code: string; unit_rate: string; effective_from: string;
                 effective_to: string | null; status: string; source_note: string; created_by: string | null; approved_by: string | null; approved_at: string | null;
                 service_name: string; sgha_section: string; min_quantity: string | null; round_up: boolean; on_quotation: boolean };
type UserRow = { id: string; email: string | null; username: string | null; must_change_password: boolean; full_name: string; role: string; active: boolean; is_demo: boolean; all_stations: boolean; station_ids: string[];
                 stations: string; permissions: { currency: string; approve_limit: string | null; can_handoff: boolean }[] };

const TIME_ZONES = ["Asia/Kathmandu", "Asia/Dhaka", "Asia/Qatar", "Asia/Dubai", "Asia/Riyadh", "Asia/Kuala_Lumpur", "Asia/Kuwait", "Asia/Kolkata"];

function Stations() {
  const toast = useToast();
  const [editing, setEditing] = useState<{ row: StationRow; reload: () => void } | null>(null);
  return <>
  <Section<StationRow> title="Stations" noun="station" path="/admin/stations"
    columns={[{ head: "Code", cell: (r) => <strong>{r.code}</strong> }, { head: "Name", cell: (r) => <>{r.name}{r.is_demo && <span className="muted"> (demo)</span>}</> },
              { head: "Time zone", cell: (r) => r.timezone },
              { head: "Flight times logged", cell: (r) => (r.record_times ? "Yes" : "No") }, { head: "Status", cell: activeCell }]}
    createFields={[{ name: "code", label: "IATA code", required: true, upper: true }, { name: "name", label: "Name", required: true },
                   { name: "timezone", label: "Time zone", required: true, hint: "IANA name, for example Asia/Kathmandu" },
                   { name: "record_times", label: "Log scheduled and actual times", type: "select", required: true,
                     options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No (as at KTM)" }]}]}
    toBody={(v) => ({ ...v, record_times: v.record_times !== "no" })}
    actions={(r, reload) => <>
      <button className="btn btn-quiet" onClick={() => setEditing({ row: r, reload })} aria-label={`Edit ${r.code}`}>Edit</button>
      <Toggle path="/admin/stations" row={r} reload={reload} />
      <TimesToggle row={r} reload={reload} />
    </>} />
  {editing && (
    <FormDialog title={`Edit station ${editing.row.code}`} submitLabel="Save changes"
      fields={[{ name: "name", label: "Name", required: true },
               { name: "timezone", label: "Time zone", required: true, type: "select",
                 options: [...new Set([editing.row.timezone, ...TIME_ZONES])].map((z) => ({ value: z, label: z })),
                 hint: "The station's local time. Flight times already saved keep their moment and are shown in the new local time." },
               { name: "record_times", label: "Log scheduled and actual times", type: "select", required: true,
                 options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No (as at KTM)" }] }]}
      initial={{ name: editing.row.name, timezone: editing.row.timezone, record_times: editing.row.record_times ? "yes" : "no" }}
      onClose={() => setEditing(null)}
      onSubmit={async (v) => {
        await api.patch(`/admin/stations/${editing.row.id}`, { name: v.name.trim(), timezone: v.timezone, record_times: v.record_times !== "no" });
        editing.reload(); toast(`${editing.row.code} saved.`);
      }} />
  )}
  </>;
}

function TimesToggle({ row, reload }: { row: StationRow; reload: () => void }) {
  const toast = useToast();
  return <button className="btn btn-quiet" onClick={() => api.patch(`/admin/stations/${row.id}`, { record_times: !row.record_times }).then(reload).catch((e) => toast(e.message, "bad"))}>
    {row.record_times ? "Stop logging times" : "Log times"}</button>;
}

/** Registrations offered in the flight log; the type is filled in from here. The MTOW is used for charges
 *  based on aircraft weight (for example the Doha landing fee) when none is typed on the flight. */
export function AircraftList() {
  const toast = useToast();
  const [weigh, setWeigh] = useState<{ row: AircraftRow; reload: () => void } | null>(null);
  const mtowField: FieldDef = { name: "mtow_kg", label: "MTOW (kg)", hint: "Maximum take-off weight, for example 77000. Used for weight-based airport charges." };
  const kgOf = (v: string) => { const n = Number((v ?? "").replace(/[^0-9]/g, "")); return n > 0 ? n : null; };
  return <>
    <Section<AircraftRow> title="Aircraft" noun="aircraft" path="/admin/aircraft"
      columns={[{ head: "Registration", cell: (r) => <strong>{r.registration}</strong> }, { head: "Type", cell: (r) => r.aircraft_type },
                { head: "MTOW (kg)", num: true, cell: (r) => r.mtow_kg ? r.mtow_kg.toLocaleString("en-US") : <span className="muted">Not set</span> },
                { head: "Status", cell: activeCell }]}
      createFields={[{ name: "registration", label: "Registration", required: true, upper: true, hint: "For example 9N-ALM" },
                     { name: "aircraft_type", label: "Aircraft type", required: true, upper: true, hint: "For example A320" }, mtowField]}
      toBody={(v) => ({ registration: v.registration, aircraft_type: v.aircraft_type, mtow_kg: kgOf(v.mtow_kg) })}
      actions={(r, reload) => <>
        <button className="btn btn-quiet" onClick={() => setWeigh({ row: r, reload })}>Set MTOW</button>
        <button className="btn btn-quiet" onClick={() => api.patch(`/admin/aircraft/${r.registration}`, { active: !r.active }).then(reload).catch((e) => toast(e.message, "bad"))}>
          {r.active ? "Deactivate" : "Activate"}</button></>} />
    {weigh && (
      <FormDialog title={`MTOW of ${weigh.row.registration}`} fields={[{ ...mtowField, required: true }]} submitLabel="Save MTOW"
                  initial={{ mtow_kg: weigh.row.mtow_kg?.toString() ?? "" }} onClose={() => setWeigh(null)}
                  onSubmit={async (v) => {
                    const kg = kgOf(v.mtow_kg);
                    if (!kg) throw new Error("Enter the MTOW in kg, for example 77000");
                    await api.patch(`/admin/aircraft/${weigh.row.registration}`, { mtow_kg: kg }); weigh.reload(); toast("MTOW saved.");
                  }} />
    )}
  </>;
}

function Vendors() {
  return <Section<VendorRow> title="Vendors" noun="vendor" path="/admin/vendors"
    columns={[{ head: "Code", cell: (r) => <strong>{r.code}</strong> }, { head: "Name", cell: (r) => r.name }, { head: "Status", cell: activeCell }]}
    createFields={[{ name: "code", label: "Vendor code", required: true, upper: true, hint: "2 to 12 letters or digits" }, { name: "name", label: "Name", required: true }]}
    actions={(r, reload) => <Toggle path="/admin/vendors" row={r} reload={reload} />} />;
}

function useOptions() {
  const stations = useQuery({ queryKey: ["admin", "/admin/stations", "opts"], queryFn: () => api.get<StationRow[]>("/admin/stations") });
  const vendors = useQuery({ queryKey: ["admin", "/admin/vendors", "opts"], queryFn: () => api.get<VendorRow[]>("/admin/vendors") });
  const contracts = useQuery({ queryKey: ["admin", "/admin/contracts", "opts"], queryFn: () => api.get<ContractRow[]>("/admin/contracts") });
  const services = useQuery({ queryKey: ["service-types"], queryFn: () => api.get<ServiceType[]>("/service-types") });
  return {
    stationList: stations.data ?? [],
    stations: (stations.data ?? []).map((s) => ({ value: s.id, label: `${s.code} ${s.name}` })),
    vendors: (vendors.data ?? []).map((v) => ({ value: v.id, label: v.name })),
    contracts: (contracts.data ?? []).map((c) => ({ value: c.id, label: `${c.reference} (${c.station}, ${c.vendor}, ${c.currency})` })),
    services: (services.data ?? []).map((s) => ({ value: s.code, label: `${s.name} (${s.unit})` })),
  };
}

function Services() {
  const toast = useToast();
  return <Section<ServiceRow> title="Service catalogue" noun="service" path="/admin/service-types"
    columns={[{ head: "Agreement section", cell: (r) => r.sgha_section }, { head: "Service", cell: (r) => <strong>{r.name}</strong> }, { head: "Unit", cell: (r) => r.unit },
              { head: "Category", cell: (r) => r.category }, { head: "Code", cell: (r) => r.code }, { head: "Aircraft types", cell: (r) => r.aircraft_types ?? "Any" },
              { head: "Station grid column", cell: (r) => r.common ? "Yes" : <span className="muted">Service sheet only</span> }]}
    createFields={[{ name: "code", label: "Code", required: true, upper: true, hint: "Letters, digits and underscore, for example GPU_28V_NB" },
                   { name: "name", label: "Service", required: true }, { name: "unit", label: "Unit", required: true, hint: "As written in the agreement, for example per hour (minimum one hour)" },
                   { name: "sgha_section", label: "Agreement section", hint: "For example 3.4.1 (1)" }, { name: "category", label: "Category", required: true },
                   { name: "aircraft_types", label: "Aircraft types (optional)", upper: true, hint: "Comma separated, for example A319,A320" }]}
    toBody={(v) => ({ ...v, sgha_section: v.sgha_section ?? "", aircraft_types: v.aircraft_types || null })}
    actions={(r, reload) => <button className="btn btn-quiet" onClick={() => api.patch(`/admin/service-types/${r.code}`, { common: !r.common }).then(reload).catch((e) => toast(e.message, "bad"))}>{r.common ? "Remove from grid" : "Show in grid"}</button>} />;
}

type Agreement = { key: string; title: string; reference: string; vendor: string; currency: string; station_hint: string; valid_from: string;
                   valid_to: string | null; services: number; rates: number; unclear: number; loaded_at_station: string | null;
                   multi_station: boolean; loaded_at_stations: string[] };

/** Signed agreements already transcribed into the system, loadable as draft rates in one step. */
function AgreementLoader() {
  const o = useOptions();
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: ["admin", "agreements"], queryFn: () => api.get<Agreement[]>("/admin/agreements") });
  const [loading, setLoading] = useState<Agreement | null>(null);
  if (!list.data?.length) return null;
  return (
    <section className="panel panel-pad" style={{ marginBottom: 10 }} aria-labelledby="agr-h">
      <h2 id="agr-h">Signed agreements ready to load</h2>
      <table className="grid" aria-label="Signed agreements ready to load">
        <thead><tr><th>Agreement</th><th>Vendor</th><th>Valid</th><th className="num">Services</th><th>Status</th><th /></tr></thead>
        <tbody>{list.data.map((a) => (
          <tr key={a.key}>
            <td><strong>{a.title}</strong><div className="muted">{a.reference}</div></td><td>{a.vendor}</td><td>{a.valid_from} {a.valid_to ? `to ${a.valid_to}` : "onwards"}, {a.currency}</td>
            <td className="num">{a.services}</td>
            <td>{a.loaded_at_station ? <Status value="SUCCEEDED" label={`Loaded for ${a.loaded_at_station}`} /> : <span className="muted">Not loaded</span>}</td>
            <td>{(!a.loaded_at_station || a.multi_station) && <button className="btn btn-primary" onClick={() => setLoading(a)}>{a.loaded_at_station ? "Load for another station" : "Load agreement"}</button>}</td>
          </tr>
        ))}</tbody>
      </table>
      {loading && <FormDialog title={`Load ${loading.title} (${loading.reference})`} submitLabel="Load as draft rates" onClose={() => setLoading(null)}
        initial={{ station_id: o.stationList.find((s) => loading.station_hint.includes(s.code) && !loading.loaded_at_stations.includes(s.code))?.id ?? "" }}
        fields={[{ name: "station_id", label: `Station this agreement covers (${loading.station_hint})`, type: "select", options: o.stations, required: true,
                   hint: `${loading.rates} rates are entered as drafts in your name.${loading.multi_station ? " If the station already has a contract with this vendor, the services are added to it." : ""} Another administrator checks them against the signed copy and approves them. ${loading.unclear ? `${loading.unclear} amount(s) could not be read from the scan and are marked for correction.` : ""}` }]}
        onSubmit={async (v) => {
          const res = await api.post<{ drafts: number; unclear: number }>(`/admin/agreements/${loading.key}/load`, v);
          qc.invalidateQueries({ queryKey: ["admin"] }); qc.invalidateQueries({ queryKey: ["home"] });
          toast(`${res.drafts} draft rates loaded. Ask another administrator to check and approve them.`);
        }} />}
      {o.stationList.length === 0 && <p className="muted">Add the station first (Stations tab).</p>}
    </section>
  );
}

function Contracts() {
  const o = useOptions();
  const toast = useToast();
  const qc = useQueryClient();
  const [escalating, setEscalating] = useState<ContractRow | null>(null);
  const [guarantee, setGuarantee] = useState<ContractRow | null>(null);
  const [shown, setShown] = useState<ContractRow | null>(null);
  const approveDrafts = async (c: ContractRow) => {
    if (!window.confirm(`Approve every draft rate of ${c.reference} that another administrator entered? Check them against the signed agreement first.`)) return;
    try {
      const res = await api.post<{ approved: number; not_approved: string[] }>(`/admin/contracts/${c.id}/approve-drafts`);
      qc.invalidateQueries({ queryKey: ["admin"] });
      toast(`${res.approved} rate(s) approved.` + (res.not_approved.length ? ` ${res.not_approved.length} not approved: ${res.not_approved.slice(0, 3).join(" | ")}` : ""), res.not_approved.length ? "bad" : "good");
    } catch (e) { toast((e as Error).message, "bad"); }
  };
  return <>
  <AgreementLoader />
  <Section<ContractRow> title="Contracts" noun="contract" path="/admin/contracts"
    columns={[{ head: "Reference", cell: (r) => <button className="btn-link" onClick={() => setShown(r)}><strong>{r.reference}</strong></button> }, { head: "Station", cell: (r) => r.station }, { head: "Vendor", cell: (r) => r.vendor },
              { head: "Currency", cell: (r) => r.currency }, { head: "Valid from", cell: (r) => r.valid_from }, { head: "Valid to", cell: (r) => r.valid_to ?? "Open-ended" },
              { head: "Minimum yearly increase", cell: (r) => r.escalation_min_pct !== null ? `${Number(r.escalation_min_pct)}%` : <span className="muted">None agreed</span> },
              { head: "Status", cell: activeCell }]}
    createFields={[{ name: "reference", label: "Contract reference", required: true }, { name: "station_id", label: "Station", type: "select", options: o.stations, required: true },
                   { name: "vendor_id", label: "Vendor", type: "select", options: o.vendors, required: true }, { name: "currency", label: "Currency", required: true, upper: true, hint: "3-letter code, for example USD" },
                   { name: "valid_from", label: "Valid from", type: "date", required: true }, { name: "valid_to", label: "Valid to (optional)", type: "date" },
                   { name: "escalation_min_pct", label: "Minimum yearly increase, % (optional)" }, { name: "notes", label: "Notes (optional)" }]}
    toBody={(v) => ({ ...v, valid_to: v.valid_to || null, payment_terms_days: v.payment_terms_days ? Number(v.payment_terms_days) : null,
                      escalation_min_pct: v.escalation_min_pct || null, notes: v.notes ?? "" })}
    actions={(r, reload) => <>
      <button className="btn" onClick={() => approveDrafts(r)}>Approve drafts</button>{" "}
      <button className="btn" onClick={() => setEscalating(r)}>Escalate rates</button>{" "}
      <button className="btn" onClick={() => setGuarantee(r)}>Bank guarantee</button>
      <Toggle path="/admin/contracts" row={r} reload={reload} />
    </>} />
  {shown && <Dialog title={`${shown.reference}, ${shown.vendor}, ${shown.station}`} onClose={() => setShown(null)}>
    <dl className="dl"><dt>Currency</dt><dd>{shown.currency}</dd><dt>Validity</dt><dd>{shown.valid_from} to {shown.valid_to ?? "open-ended"}</dd>
      <dt>Payment terms</dt><dd>{shown.payment_terms_days !== null ? `${shown.payment_terms_days} days from invoice date` : "Not set"}</dd>
      <dt>Yearly increase</dt><dd>{shown.escalation_min_pct !== null ? `At least ${Number(shown.escalation_min_pct)}%` : "None agreed"}</dd>
      <dt>Bank guarantee</dt><dd>{shown.guarantee_until ? `Valid until ${shown.guarantee_until}${shown.guarantee_note ? `, ${shown.guarantee_note}` : ""}` : "Not recorded"}</dd></dl>
    <p style={{ marginTop: 8 }}>{shown.notes || "No notes."}</p>
  </Dialog>}
  {guarantee && <FormDialog title={`Bank guarantee held under ${guarantee.reference}`} submitLabel="Save" onClose={() => setGuarantee(null)}
    initial={{ guarantee_until: guarantee.guarantee_until ?? "", guarantee_note: guarantee.guarantee_note ?? "" }}
    fields={[{ name: "guarantee_until", label: "Valid until", type: "date", hint: "The dashboard warns 60 days before it ends. Leave empty if there is none." },
             { name: "guarantee_note", label: "Note (optional)", hint: "For example the amount and the bank. No account numbers." }]}
    onSubmit={async (v) => {
      await api.patch(`/admin/contracts/${guarantee.id}`, { guarantee_until: v.guarantee_until || null, guarantee_note: v.guarantee_note ?? "" });
      qc.invalidateQueries({ queryKey: ["admin"] });
      toast("Bank guarantee saved.");
    }} />}
  {escalating && <FormDialog title={`Escalate rates of ${escalating.reference}`} submitLabel="Create draft rates" onClose={() => setEscalating(null)}
    fields={[{ name: "effective_from", label: "New rates effective from", type: "date", required: true },
             { name: "percent", label: "Increase, %", required: true, hint: escalating.escalation_min_pct !== null ? `The agreement's minimum is ${Number(escalating.escalation_min_pct)}%. Use the vendor's notified figure.` : "Use the vendor's notified figure." },
             { name: "source_note", label: "Source of the figure", required: true, hint: "For example the vendor's rate notice reference. Drafts apply only after another administrator approves them." }]}
    onSubmit={async (v) => {
      const res = await api.post<{ drafts_created: number; skipped_existing: number }>(`/admin/contracts/${escalating.id}/escalate`, v);
      qc.invalidateQueries({ queryKey: ["admin"] });
      toast(`${res.drafts_created} draft rate(s) created` + (res.skipped_existing ? `, ${res.skipped_existing} already existed.` : "."));
    }} />}
  </>;
}

function Rates() {
  const o = useOptions();
  const me = useMe();
  const toast = useToast();
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<RateRow | null>(null);
  const qc = useQueryClient();
  const today = new Date().toISOString().slice(0, 10);
  const post = (path: string, reload: () => void, done: string) => api.post(path).then(() => { reload(); toast(done); }).catch((e) => toast(e.message, "bad"));
  const timing = (r: RateRow) => r.status !== "APPROVED" ? null : r.effective_from > today ? "Starts later" : r.effective_to && r.effective_to < today ? "Ended" : "In effect";
  return <>
  {editing && <FormDialog title={`Correct draft: ${editing.service_name}`} submitLabel="Save draft" onClose={() => setEditing(null)}
    initial={{ unit_rate: editing.unit_rate, source_note: editing.source_note }}
    fields={[{ name: "unit_rate", label: `Unit rate, ${editing.currency}`, required: true, hint: "Check it against the signed agreement. You become the person who entered it, so another administrator must approve." },
             { name: "source_note", label: "Source", hint: "Say what you checked it against." }]}
    onSubmit={async (v) => { await api.patch(`/admin/rate-versions/${editing.id}`, v); qc.invalidateQueries({ queryKey: ["admin", "/admin/rate-versions"] }); toast("Draft corrected."); }} />}
  <Section<RateRow> title="Rate versions" noun="rate version" path="/admin/rate-versions" extraParams={{ status }}
    filters={<div className="filter"><label htmlFor="rate-status">Approval status</label>
      <select id="rate-status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option><option value="DRAFT">Draft, awaiting approval</option><option value="APPROVED">Approved</option><option value="RETIRED">Retired</option></select></div>}
    columns={[{ head: "Station", cell: (r) => r.station }, { head: "Contract", cell: (r) => r.contract }, { head: "Section", cell: (r) => r.sgha_section },
              { head: "Service", cell: (r) => <span title={r.service_code}>{r.service_name}</span> },
              { head: "Unit rate", num: true, cell: (r) => r.on_quotation ? <span className="muted">On quotation</span> : <strong>{Number(r.unit_rate).toLocaleString("en-US", { maximumFractionDigits: 4 })}</strong> }, { head: "Currency", cell: (r) => r.currency },
              { head: "Charging rule", cell: (r) => [r.min_quantity ? `Minimum ${r.min_quantity}` : "", r.round_up ? "Part units rounded up" : ""].filter(Boolean).join("; ") || <span className="muted">None</span> },
              { head: "Effective from", cell: (r) => <strong>{r.effective_from}</strong> }, { head: "Effective to", cell: (r) => r.effective_to ?? "Open-ended" },
              { head: "Approval status", cell: (r) => <><Status value={r.status === "DRAFT" ? "RETURNED" : r.status} label={r.status === "DRAFT" ? "Draft, awaiting approval" : undefined} />{timing(r) && <span className="muted"> {timing(r)}</span>}</> },
              { head: "Approved by", cell: (r) => r.status === "APPROVED" ? `${r.approved_by}, ${r.approved_at?.slice(0, 10)}` : <span className="muted">Entered by {r.created_by ?? "unknown"}</span> },
              { head: "Source", cell: (r) => r.source_note.startsWith("UNCLEAR") ? <strong className="neg" title={r.source_note}>{r.source_note.slice(0, 70)}…</strong> : <span className="muted" title={r.source_note}>{r.source_note.slice(0, 40)}</span> }]}
    createFields={[{ name: "contract_id", label: "Contract", type: "select", options: o.contracts, required: true }, { name: "service_code", label: "Service", type: "select", options: o.services, required: true },
                   { name: "unit_rate", label: "Unit rate", required: true }, { name: "effective_from", label: "Effective from", type: "date", required: true },
                   { name: "effective_to", label: "Effective to (optional)", type: "date" },
                   { name: "min_quantity", label: "Minimum chargeable quantity (optional)", hint: "For example 1 for 'per hour, minimum one hour'" },
                   { name: "round_up", label: "Part units", type: "select", options: [{ value: "no", label: "Charged as used" }, { value: "yes", label: "Rounded up ('or part thereof')" }] },
                   { name: "on_quotation", label: "Rate basis", type: "select", options: [{ value: "no", label: "Fixed unit rate" }, { value: "yes", label: "On quotation (to be informed): enter unit rate 0" }] },
                   { name: "source_note", label: "Source (agreement reference)", hint: "A new rate is a draft until a second administrator approves it." }]}
    toBody={(v) => ({ ...v, effective_to: v.effective_to || null, source_note: v.source_note ?? "", min_quantity: v.min_quantity || null,
                      round_up: v.round_up === "yes", on_quotation: v.on_quotation === "yes" })}
    actions={(r, reload) => <>
      {r.status === "DRAFT" && <button className="btn btn-quiet" onClick={() => setEditing(r)}>Correct</button>}
      {r.status === "DRAFT" && (r.created_by === me.full_name
        ? <span className="muted">Needs another administrator </span>
        : <button className="btn" onClick={() => post(`/admin/rate-versions/${r.id}/approve`, reload, "Rate approved.")}>Approve</button>)}
      {r.status !== "RETIRED" && <button className="btn btn-quiet" onClick={() => window.confirm("Retire this rate? Its service will no longer be offered for new dates.") && post(`/admin/rate-versions/${r.id}/retire`, reload, "Rate retired.")}>Retire</button>}
    </>} />
  </>;
}

function Users() {
  const o = useOptions();
  const [editing, setEditing] = useState<UserRow | null>(null);
  const roles = ["STATION_AGENT", "STATION_MANAGER", "CONTRACT_TEAM", "FLIGHT_DISPATCH", "ADMIN"].map((r) => ({ value: r, label: r === "STATION_MANAGER" ? "sector manager" : r === "FLIGHT_DISPATCH" ? "flight dispatcher (FOCS)" : r.replace("_", " ").toLowerCase() }));
  return <>
    <p className="guide">Everyone signs in with the username or email you give them here and a temporary password you tell them
      in person. They must choose their own password the first time they sign in. Use <strong>Edit access</strong> to change a
      role or stations, reset a forgotten password, or deactivate someone who has left.</p>
    <Section<UserRow> title="Users" noun="user" path="/admin/users"
      columns={[{ head: "Name", cell: (r) => <strong>{r.full_name}</strong> }, { head: "Username", cell: (r) => r.username ?? <span className="muted">none</span> },
                { head: "Email", cell: (r) => r.email ?? <span className="muted">none</span> }, { head: "Role", cell: (r) => r.role === "STATION_MANAGER" ? "sector manager" : r.role.replace("_", " ").toLowerCase() },
                { head: "Stations", cell: (r) => r.stations },
                { head: "Status", cell: (r) => <><Status value={r.active ? "ACTIVE" : "INACTIVE"} />{r.active && r.must_change_password && <span className="muted"> has not chosen a password yet</span>}{r.is_demo && <span className="muted"> demo</span>}</> }]}
      createFields={[{ name: "full_name", label: "Full name", required: true },
                     { name: "username", label: "Username", hint: "Letters, digits, dot, dash or underscore, for example ktm.staff1. Give a username, an email, or both." },
                     { name: "email", label: "Work email (optional)" },
                     { name: "role", label: "Role", type: "select", options: roles, required: true },
                     { name: "station_id", label: "Station (for station staff and sector managers)", type: "select", options: o.stations },
                     { name: "password", label: "Temporary password", type: "password", required: true, hint: "At least 8 characters. Tell it to the person; they choose their own when they first sign in." }]}
      toBody={(v) => {
        const station = v.role === "STATION_AGENT" || v.role === "STATION_MANAGER";
        return { full_name: v.full_name, role: v.role, password: v.password, username: v.username?.trim() || null, email: v.email?.trim() || null,
                 all_stations: !station, station_ids: station && v.station_id ? [v.station_id] : [], must_change_password: true };
      }}
      actions={(r) => <button className="btn" onClick={() => setEditing(r)}>Edit access</button>} />
    {editing && <UserDialog user={editing} stations={o.stationList} roles={roles} onClose={() => setEditing(null)} />}
  </>;
}

function UserDialog({ user, stations, roles, onClose }: { user: UserRow; stations: StationRow[]; roles: Opt[]; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [role, setRole] = useState(user.role);
  const [active, setActive] = useState(user.active);
  const [all, setAll] = useState(user.all_stations);
  const [ids, setIds] = useState(new Set(user.station_ids));
  const [username, setUsername] = useState(user.username ?? "");
  const [email, setEmail] = useState(user.email ?? "");
  const [temp, setTemp] = useState("");
  const [error, setError] = useState("");
  const me = useMe();
  const resetPassword = async () => {
    setError("");
    try {
      await api.patch(`/admin/users/${user.id}`, { password: temp });
      setTemp(""); toast(`Temporary password set. ${user.full_name} must choose a new one at next sign-in.`);
      qc.invalidateQueries({ queryKey: ["admin", "/admin/users"] });
    } catch (err) { setError((err as Error).message); }
  };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.patch(`/admin/users/${user.id}`, { role, active, all_stations: all, station_ids: [...ids],
        username: username.trim() || null, email: email.trim() || null });
      qc.invalidateQueries({ queryKey: ["admin", "/admin/users"] }); toast("Access updated."); onClose();
    } catch (err) { setError((err as Error).message); }
  };
  return (
    <Dialog title={`Access for ${user.full_name}`} onClose={onClose}>
      <form onSubmit={save}>
        <div className="form-grid">
          <Field label="Username">{(p) => <input {...p} value={username} autoCapitalize="off" spellCheck={false} onChange={(e) => setUsername(e.target.value)} />}</Field>
          <Field label="Email">{(p) => <input {...p} type="email" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <Field label="Role">{(p) => <select {...p} value={role} onChange={(e) => setRole(e.target.value)}>{roles.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}</select>}</Field>
          <Field label="Account">{(p) => <select {...p} value={active ? "1" : "0"} onChange={(e) => setActive(e.target.value === "1")}><option value="1">Active</option><option value="0">Deactivated</option></select>}</Field>
        </div>
        <fieldset style={{ border: "1px solid var(--rule)", borderRadius: 3, marginBottom: 10 }}>
          <legend>Stations</legend>
          <label><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} style={{ minHeight: 0 }} /> All stations</label>
          {!all && <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 6 }}>{stations.map((s) => (
            <label key={s.id}><input type="checkbox" style={{ minHeight: 0 }} checked={ids.has(s.id)} onChange={() => setIds((x) => { const n = new Set(x); if (n.has(s.id)) n.delete(s.id); else n.add(s.id); return n; })} /> {s.code}</label>
          ))}</div>}
        </fieldset>
        {user.id !== me.id && (
          <fieldset style={{ border: "1px solid var(--rule)", borderRadius: 3, marginTop: 10 }}>
            <legend>Forgotten password</legend>
            <div className="toolbar">
              <div className="filter"><label htmlFor="temp-pw">New temporary password (8 or more characters)</label>
                <input id="temp-pw" type="password" autoComplete="new-password" value={temp} onChange={(e) => setTemp(e.target.value)} /></div>
              <button type="button" className="btn" disabled={temp.length < 8} onClick={resetPassword}>Reset password</button>
            </div>
            <p className="muted" style={{ marginTop: 6 }}>Tell it to the person. They must choose their own the next time they sign in.</p>
          </fieldset>
        )}
        {error && <div className="notice notice-bad" role="alert" style={{ marginTop: 10 }}>{error}</div>}
        <div className="actions"><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary">Save access</button></div>
      </form>
    </Dialog>
  );
}

type AuditRow = { id: number; at: string; actor: string; action: string; entity_type: string; entity_id: string; station: string | null; detail: Record<string, unknown> };
function Audit() {
  const [q, draft, setDraft] = useSearch();
  const [params, setParams] = useSearchParams();
  const page = Number(params.get("page") ?? 1);
  const entity = params.get("entity") ?? "", from = params.get("from") ?? "", to = params.get("to") ?? "";
  const set = (k: string, v: string) => { const n = new URLSearchParams(params); if (v) n.set(k, v); else n.delete(k); if (k !== "page") n.delete("page"); setParams(n, { replace: true }); };
  const list = useQuery({ queryKey: ["admin", "audit", q, entity, from, to, page], placeholderData: keepPreviousData,
    queryFn: () => api.get<Page<AuditRow>>("/admin/audit" + qs({ q, entity_type: entity, date_from: from, date_to: to, page })) });
  return (
    <div className="panel">
      <div className="filters">
        <div className="filter"><label htmlFor="audit-q">Search user, action, record or detail</label><input id="audit-q" type="search" value={draft} onChange={(e) => setDraft(e.target.value)} style={{ width: 260 }} /></div>
        <div className="filter"><label htmlFor="audit-e">Record type</label>
          <select id="audit-e" value={entity} onChange={(e) => set("entity", e.target.value)}>
            <option value="">All</option>{["flight_log", "rate_version", "contract", "vendor", "station", "user", "job"].map((x) => <option key={x} value={x}>{x.replace("_", " ")}</option>)}
          </select></div>
        <div className="filter"><label htmlFor="audit-f">From (UTC)</label><input id="audit-f" type="date" value={from} onChange={(e) => set("from", e.target.value)} /></div>
        <div className="filter"><label htmlFor="audit-t">To (UTC)</label><input id="audit-t" type="date" value={to} onChange={(e) => set("to", e.target.value)} /></div>
      </div>
      {list.isPending ? <Loading label="Loading audit history" /> : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} />
        : list.data.items.length === 0 ? <Empty title="No audit entries match" hint="Widen the dates or clear the search." /> : (
          <>
            <div className="table-wrap"><table className="grid" aria-label="Audit history">
              <thead><tr><th>When (UTC)</th><th>User</th><th>Action</th><th>Record</th><th>Station</th><th>Detail</th></tr></thead>
              <tbody>{list.data.items.map((r) => (
                <tr key={r.id}><td>{utcStamp(r.at)}</td><td>{r.actor}</td><td><strong>{r.action}</strong></td><td>{r.entity_type} {r.entity_id.slice(0, 8)}</td><td>{r.station ?? ""}</td>
                  <td className="wrap">{Object.entries(r.detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join("; ")}</td></tr>
              ))}</tbody>
            </table></div>
            <Pager page={page} pageSize={50} total={list.data.total} onPage={(p) => set("page", p > 1 ? String(p) : "")} />
          </>
        )}
    </div>
  );
}

type DemoStatus = { loaded: boolean; can_load: boolean; load_blocked_reason: string | null;
                   counts: { stations: number; vendors: number; people: number; flight_records: number; invoices: number; contracts: number } };

/** Load invented data to try the system, then remove it exactly, leaving only real data. */
function DemoData() {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["admin", "demo-data"], queryFn: () => api.get<DemoStatus>("/admin/demo-data") });
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const refresh = () => { qc.invalidateQueries(); };
  const load = async () => {
    setBusy(true); setError("");
    try { await api.post("/admin/demo-data/load"); toast("Demo data loaded. Sign out to try it as station staff, sector manager, reviewer, approver or Finance."); refresh(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const remove = async () => {
    setBusy(true); setError("");
    try {
      const r = await api.post<{ removed: Record<string, number> }>("/admin/demo-data/remove", { confirm: typed });
      setConfirming(false); setTyped("");
      toast(`Demo data removed: ${r.removed.stations} stations, ${r.removed.people} people, ${r.removed.flight_records} flight records. Only real data is left.`);
      refresh();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  if (!q.data) return null;
  const d = q.data;
  return (
    <section className="panel panel-pad" style={{ marginBottom: 10 }} aria-labelledby="demo-h" data-testid="demo-data">
      <h2 id="demo-h">Demo data</h2>
      {d.loaded ? (
        <>
          <p><Status value="RETURNED" label="Loaded" /> {d.counts.stations} stations, {d.counts.people} people, {d.counts.contracts} contracts,{" "}
            {d.counts.flight_records} flight records are invented, for testing.
            Demo people can sign in from the sign-in page to try each role.</p>
          <p>When you are done testing, remove it. Everything demo goes, including its documents and history.
            Your own administrator account and anything real you entered stay.</p>
          <button className="btn btn-danger" onClick={() => setConfirming(true)}>Remove demo data</button>
        </>
      ) : (
        <>
          <p><Status value="SUCCEEDED" label="None" /> This system holds no demo data.</p>
          {d.can_load
            ? <><p className="muted">To try the system first, load invented stations, people, flights (including the Doha QAS agreement). You can remove all of it later in one step.</p>
                <button className="btn" disabled={busy} onClick={load}>{busy ? "Loading…" : "Load demo data"}</button></>
            : d.load_blocked_reason && <p className="muted">{d.load_blocked_reason}</p>}
        </>
      )}
      {error && !confirming && <div className="notice notice-bad" role="alert" style={{ marginTop: 10 }}>{error}</div>}
      {confirming && (
        <Dialog title="Remove all demo data" onClose={() => { setConfirming(false); setTyped(""); setError(""); }}>
          <p>This permanently deletes {d.counts.stations} demo stations, {d.counts.people} demo people, {d.counts.contracts} contracts,{" "}
            {d.counts.flight_records} flight records, with their history. It cannot be undone.</p>
          <p>Your administrator account and real data are kept.</p>
          <Field label="Type REMOVE DEMO DATA to confirm" error={error}>
            {(p) => <input {...p} value={typed} autoComplete="off" onChange={(e) => setTyped(e.target.value)} autoFocus />}
          </Field>
          <div className="actions">
            <button className="btn" onClick={() => { setConfirming(false); setTyped(""); }}>Cancel</button>
            <button className="btn btn-primary" disabled={busy || typed.trim().toUpperCase() !== "REMOVE DEMO DATA"} onClick={remove}>{busy ? "Removing…" : "Remove demo data"}</button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

type Job = { id: string; task_name: string; args: Record<string, string>; status: string; attempts: number; last_error: string | null; created_at: string; updated_at: string };
function Jobs() {
  const toast = useToast();
  const [status, setStatus] = useState("FAILED");
  const list = useQuery({ queryKey: ["admin", "jobs", status], queryFn: () => api.get<Page<Job> & { counts: Record<string, number> }>("/admin/jobs" + qs({ status })), refetchInterval: 15000 });
  const [shown, setShown] = useState<Job | null>(null);
  return (
    <>
    <DemoData />
    <div className="panel">
      <div className="filters">
        <div className="filter"><label htmlFor="job-status">Show</label>
          <select id="job-status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="FAILED">Failed</option><option value="STUCK">Stuck over 10 minutes</option><option value="QUEUED">Queued</option><option value="SUCCEEDED">Succeeded</option><option value="">All</option>
          </select></div>
        {list.data && <span role="status">{["FAILED", "QUEUED", "RUNNING", "SUCCEEDED"].map((s) => <span key={s} style={{ marginRight: 14 }}><Status value={s} /> {list.data.counts[s] ?? 0}</span>)}</span>}
      </div>
      {list.isPending ? <Loading label="Loading jobs" /> : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} />
        : list.data.items.length === 0 ? <Empty title={status === "FAILED" ? "No failed jobs" : "No jobs in this state"} hint={status === "FAILED" ? "Background jobs that fail appear here with their error." : undefined} /> : (
          <div className="table-wrap"><table className="grid" aria-label="Background jobs">
            <thead><tr><th>Job</th><th>For</th><th>Status</th><th className="num">Attempts</th><th>Created (UTC)</th><th>Last update (UTC)</th><th>Error</th><th /></tr></thead>
            <tbody>{list.data.items.map((j) => (
              <tr key={j.id}><td>{j.task_name.replace(/_/g, " ")}</td><td>{Object.values(j.args).join(", ").slice(0, 8)}</td><td><Status value={j.status} /></td>
                <td className="num">{j.attempts}</td><td>{utcStamp(j.created_at)}</td><td>{utcStamp(j.updated_at)}</td>
                <td>{j.last_error ? <button className="btn-link" onClick={() => setShown(j)}>{j.last_error.split("\n")[0].slice(0, 60)}</button> : ""}</td>
                <td>{j.status !== "SUCCEEDED" && <button className="btn" onClick={() => api.post(`/admin/jobs/${j.id}/retry`).then(() => { toast("Job retried."); list.refetch(); }).catch((e) => toast(e.message, "bad"))}>Retry</button>}</td></tr>
            ))}</tbody>
          </table></div>
        )}
      {shown && <Dialog title="Job error" onClose={() => setShown(null)} wide><pre style={{ whiteSpace: "pre-wrap", margin: 0 }}>{shown.last_error}</pre></Dialog>}
    </div>
    </>
  );
}

export default function Admin() {
  const tabs: [string, string][] = [["stations", "Stations"], ["aircraft", "Aircraft"], ["vendors", "Vendors"], ["services", "Service catalogue"], ["contracts", "Contracts"], ["rates", "Rate versions"],
    ["users", "Users"], ["audit", "Audit history"], ["jobs", "Background jobs and demo data"]];
  return (
    <>
      <div className="page-head"><h1>Administration</h1></div>
      <nav className="tabs" aria-label="Administration sections" style={{ marginBottom: 10, background: "none", padding: 0 }}>
        {tabs.map(([to, label]) => <NavLink key={to} to={to} style={({ isActive }) => ({ padding: "8px 12px", textDecoration: "none", color: isActive ? "var(--ink)" : "var(--ink-2)", fontWeight: isActive ? 600 : 400, borderBottom: isActive ? "3px solid var(--action)" : "3px solid transparent" })}>{label}</NavLink>)}
      </nav>
      <Routes>
        <Route index element={<Navigate to="rates" replace />} />
        <Route path="stations" element={<Stations />} /><Route path="aircraft" element={<AircraftList />} /><Route path="vendors" element={<Vendors />} /><Route path="contracts" element={<Contracts />} />
        <Route path="services" element={<Services />} /><Route path="rates" element={<Rates />} /><Route path="users" element={<Users />} />
        <Route path="audit" element={<Audit />} /><Route path="jobs" element={<Jobs />} />
      </Routes>
    </>
  );
}
