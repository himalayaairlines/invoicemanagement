import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, money, qs, saveBlob } from "../api";
import type { FlightRow, RateAdjustmentInfo, StationService } from "../types";
import { CostTable, type FlightCost } from "./Rates";
import { can, Denied, Dialog, Empty, ErrorState, Loading, ReasonDialog, Status, useMe, useToast } from "../ui";

type Station = { id: string; code: string; name: string; timezone: string; utc_offset: string; local_today: string; record_times: boolean };
type Aircraft = { registration: string; aircraft_type: string; mtow_kg?: number | null };
type PeriodData = {
  station: Station; date_from: string; date_to: string; services: StationService[];
  adjustments: RateAdjustmentInfo[]; aircraft: Aircraft[]; rows: FlightRow[];
};
type FlightType = "SCHEDULE" | "CHARTER" | "VIP";
type Atb = "" | "NO_LOAD" | "LOAD";
export type Values = {
  flight_number: string; departure_date: string; arrival_date: string; route_from: string; route_to: string;
  aircraft_reg: string; aircraft_type: string; scheduled_local: string; actual_local: string;
  pax_adult: string; pax_child: string; pax_infant: string; pax_nepali: string; pax_foreign: string; pax_transit: string; pax_pob: string; pax_saarc: string;
  promo_period: boolean; transit_sectors: Record<string, string>;
  cargo_in_kg: string; cargo_out_kg: string; remarks: string; flight_type: FlightType; mtow_kg: string;
  one_leg_load: boolean; atb: Atb;
  services: Record<string, string>; not_used: string[]; service_notes: Record<string, string>; amounts: Record<string, string>;
};
type Row = {
  key: string; id?: string; version?: number; status: FlightRow["status"]; return_reason: string | null;
  values: Values; dirty: boolean; errors: Record<string, string>; operating_date?: string; verified_by_name?: string;
  amount?: string; amount_draft?: boolean; amount_complete?: boolean; cost_totals?: Record<string, string>;
};
type RowError = { index: number; field: string; message: string };
type Filter = "OPEN" | "VERIFIED" | "RETURNED";

const FILTER_LABEL: Record<Filter, string> = { OPEN: "Not verified", VERIFIED: "Verified", RETURNED: "Returned" };
const TYPE_LABEL: Record<FlightType, string> = { SCHEDULE: "Schedule", CHARTER: "Charter", VIP: "VIP" };
const ATB_LABEL: Record<Atb, string> = { "": "No ATB", NO_LOAD: "ATB without load change (50%)", LOAD: "ATB with load change (100%)" };

const blankValues = (day: string): Values => ({
  flight_number: "", departure_date: day, arrival_date: day, route_from: "", route_to: "", aircraft_reg: "", aircraft_type: "",
  scheduled_local: "", actual_local: "", pax_adult: "", pax_child: "", pax_infant: "", pax_nepali: "", pax_foreign: "", pax_transit: "", pax_pob: "", pax_saarc: "", promo_period: false, transit_sectors: {},
  cargo_in_kg: "", cargo_out_kg: "", remarks: "", flight_type: "SCHEDULE", mtow_kg: "", one_leg_load: false, atb: "",
  services: {}, not_used: [], service_notes: {}, amounts: {},
});
let seq = 0;
const newRow = (values: Values): Row => ({ key: `new-${++seq}`, status: "DRAFT", return_reason: null, values, dirty: true, errors: {} });
const fromServer = (r: FlightRow): Row => ({
  key: r.id, id: r.id, version: r.version, status: r.status, return_reason: r.return_reason, dirty: false, errors: {},
  operating_date: r.operating_date, verified_by_name: r.verified_by_name, amount: r.amount, amount_draft: r.amount_draft,
  amount_complete: r.amount_complete, cost_totals: r.cost_totals,
  values: {
    flight_number: r.flight_number, departure_date: r.departure_date, arrival_date: r.arrival_date, route_from: r.route_from,
    route_to: r.route_to, aircraft_reg: r.aircraft_reg, aircraft_type: r.aircraft_type, scheduled_local: r.scheduled_local,
    actual_local: r.actual_local, pax_adult: String(r.pax_adult), pax_child: String(r.pax_child), pax_infant: String(r.pax_infant),
    pax_nepali: r.pax_nepali, pax_foreign: r.pax_foreign, pax_transit: r.pax_transit ?? "", pax_pob: r.pax_pob ?? "", pax_saarc: r.pax_saarc ?? "", promo_period: !!r.promo_period, transit_sectors: { ...(r.transit_sectors ?? {}) }, cargo_in_kg: r.cargo_in_kg, cargo_out_kg: r.cargo_out_kg,
    remarks: r.remarks, flight_type: r.flight_type, mtow_kg: r.mtow_kg, one_leg_load: r.one_leg_load, atb: r.atb,
    services: { ...r.services }, not_used: [...r.not_used], service_notes: { ...r.service_notes }, amounts: { ...r.amounts },
  },
});
const isBlank = (r: Row) => !r.id && !r.values.flight_number.trim() && !r.values.route_from.trim() && !r.values.route_to.trim();

function todayIn(timezone: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}
function shiftDate(iso: string, days: number): string {
  const d = new Date(iso + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
function shortDate(iso: string): string {
  if (!iso) return "";
  return new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}
/** Local HH:MM to UTC using the station's offset. */
function toUtc(local: string, offset: string): string {
  const t = /^([01]?\d|2[0-3]):?([0-5]\d)$/.exec(local.trim());
  const o = /^UTC([+-])(\d\d):(\d\d)$/.exec(offset);
  if (!t || !o) return "";
  const off = (o[1] === "-" ? -1 : 1) * (Number(o[2]) * 60 + Number(o[3]));
  let m = Number(t[1]) * 60 + Number(t[2]) - off;
  const day = m < 0 ? " (day before)" : m >= 1440 ? " (next day)" : "";
  m = ((m % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")} UTC${day}`;
}
export function movementAt(v: Pick<Values, "route_from" | "route_to">, code: string): "ARR" | "DEP" | "" {
  if (v.route_to === code && v.route_from !== code) return "ARR";
  if (v.route_from === code && v.route_to !== code) return "DEP";
  return "";
}
const num = (s: string) => (s && !Number.isNaN(Number(s.replace(/,/g, ""))) ? Number(s.replace(/,/g, "")) : 0);
const fmtQty = (n: number) => String(Math.round(n * 10) / 10);

/** The amount a service is expected to cost on a flight, worked out in the browser the same way as on the
 * server (the server's figure in the service sheet is the one that counts). null = cannot tell. */
export function estimate(svc: StationService | undefined, quantity: string, v: Values, adjustments: RateAdjustmentInfo[]): number | null {
  if (!svc || svc.on_quotation || svc.basis !== "UNIT" || !svc.rate) return null;
  let q = num(quantity);
  if (svc.quantity_from === "CARGO_KG") q = num(v.cargo_in_kg) + num(v.cargo_out_kg);
  else if (svc.quantity_from === "POB_NEPALI") q = num(v.pax_nepali);
  else if (svc.quantity_from === "POB_FOREIGN") q = num(v.pax_foreign);
  else if (svc.quantity_from === "POB_TOTAL") q = num(v.pax_nepali) + num(v.pax_foreign);
  if (q <= 0) return 0;
  if (svc.min_quantity && q < Number(svc.min_quantity)) q = Number(svc.min_quantity);
  if (svc.round_up) q = Math.ceil(q);
  let unit = Number(svc.rate);
  if (svc.adjustable) {
    const parts = handlingParts(unit, adjustments.filter((a) => a.contract_id === svc.contract_id), v);
    unit = parts.net + parts.atb;
  }
  return Math.round(unit * q * 100) / 100;
}
export function adjustmentApplies(a: RateAdjustmentInfo, v: Values): boolean {
  return a.active && ({
    ALWAYS: true, CHARTER: v.flight_type === "CHARTER", VIP: v.flight_type === "VIP", ONE_LEG: v.one_leg_load,
    PROMO: v.promo_period, ATB_NO_LOAD: v.atb === "NO_LOAD", ATB_LOAD: v.atb === "LOAD",
  } as Record<string, boolean>)[a.condition];
}
/** The handling charge as NAC invoices it (same as the server): surcharges raise the charged rate; LESS the
 * discounts on the base (one-leg on the base after them); an ATB adds its percent of the charged rate. */
export function handlingParts(base: number, adjustments: RateAdjustmentInfo[], v: Values) {
  const applied = adjustments.filter((a) => adjustmentApplies(a, v));
  const pct = (a: RateAdjustmentInfo) => Number(a.percent);
  const gross = base * (1 + applied.filter((a) => pct(a) > 0 && ["ALWAYS", "CHARTER", "VIP"].includes(a.condition)).reduce((s, a) => s + pct(a), 0) / 100);
  const every = applied.filter((a) => pct(a) < 0 && ["ALWAYS", "PROMO"].includes(a.condition));
  const lessEvery = every.reduce((s, a) => s + base * -pct(a) / 100, 0);
  const after = base * (1 + every.reduce((s, a) => s + pct(a), 0) / 100);
  const lessLeg = applied.filter((a) => a.condition === "ONE_LEG").reduce((s, a) => s + after * -pct(a) / 100, 0);
  const net = gross - lessEvery - lessLeg;
  const atb = applied.filter((a) => a.condition.startsWith("ATB")).reduce((s, a) => s + gross * pct(a) / 100, 0);
  return { gross, net, atb, after };
}
/** H9 flight numbers pair up: the return of H9757 is H9758, and of H9758 is H9757. */
export function returnFlightNo(flight: string): string {
  const m = /^([A-Z0-9]{2})(\d+)([A-Z]?)$/.exec(flight.trim().toUpperCase());
  if (!m) return "";
  const n = Number(m[2]);
  return `${m[1]}${String(n % 2 ? n + 1 : n - 1).padStart(m[2].length, "0")}${m[3]}`;
}
/** Amounts can be shown before the route is typed: the flight is taken as leaving the station. */
function forPreview(v: Values, code: string): Values {
  if (v.route_from === code || v.route_to === code) return v;
  if (!v.route_from && !v.route_to) return { ...v, route_from: code, route_to: "ZZZ" };
  return v.route_from ? { ...v, route_to: code } : { ...v, route_from: code };
}
/** Two legs of one round trip: paired flight numbers (H9757/H9758), sectors reversed, within two days. */
export function isReturnPair(a: Values, b: Values): boolean {
  if (!a.flight_number || returnFlightNo(a.flight_number) !== b.flight_number.toUpperCase()) return false;
  if (!a.route_from || a.route_from !== b.route_to || a.route_to !== b.route_from) return false;
  const da = a.departure_date || a.arrival_date, db = b.departure_date || b.arrival_date;
  return !da || !db || Math.abs(new Date(da).getTime() - new Date(db).getTime()) <= 2 * 86_400_000;
}
const isCargo = (s: StationService) => s.category.startsWith("Cargo") && !s.quantity_from;
/** A service charged by aircraft weight shows the rate of this flight's aircraft (blank until the weight is known). */
function weightRate(s: StationService, mtow: number): StationService {
  if (!s.rate_bands?.length) return s;
  const band = mtow ? s.rate_bands.find((b) => (b.from ?? 0) <= mtow && mtow <= (b.to ?? Infinity)) : undefined;
  return { ...s, rate: band?.rate ?? "" };
}
/** Charges per departing passenger that are on every flight (ADF, PFC, PSSF in Doha; PSC and PSSC in Kuala Lumpur):
 * their quantity follows the flight's total POB until the station types another figure. */
// Also charged on every departing passenger: D.C.S. (handling company) at Doha; at Dhaka, Biman's boarding pass and
// baggage tag, billed on the total POB.
const POB_SERVICES = ["DCS", "BG_BOARDING_PASS", "BG_BAG_TAG"];
const followsPob = (s: StationService) => s.preselected && !s.quantity_from && s.basis === "UNIT" && !SPLIT_LINES.includes(s.code)
  && (POB_SERVICES.includes(s.code) || (/passenger/i.test(s.unit) && /depart/i.test(`${s.name} ${s.unit}`)));
/** Stations whose agreements have no air-turn-back or one-leg-load adjustment: those options are not shown. */
/** Stations where the transit passengers of a departure are entered by onward sector: their taxes differ from those
 * of point-to-point passengers (Dhaka: OW and FATT at the SAARC rate point-to-point, at the Middle East rate when
 * connecting at Kathmandu). The H9 transit and POB reports are checked against these numbers (Transit check). */
export const TRANSIT_SECTORS: Record<string, string[]> = { DAC: ["DMM", "DXB", "DOH", "KWI", "RUH"] };
const P2P_LINES = ["CAAB_OW", "CAAB_FATT"], CONNECTING_LINES = ["CAAB_OW_ASIA", "CAAB_FATT_AREA2", "CAAB_P7_NS", "CAAB_P8_NS"];
/** CAAB's P7 and P8 at the SAARC rate: the point-to-point passengers and the infants (CAAB charges infants these fees). */
const FEE_LINES = ["CAAB_P7", "CAAB_P8"];
const SPLIT_LINES = [...P2P_LINES, ...CONNECTING_LINES, ...FEE_LINES];
const hasSectors = (v: Values) => Object.values(v.transit_sectors ?? {}).some((x) => x.trim() !== "");
const sectorTotal = (v: Values) => Object.values(v.transit_sectors ?? {}).reduce((a, x) => a + num(x), 0);
/** Connecting and point-to-point passengers of a departure, as entered. */
export function passengerSplit(v: Values, code: string) {
  const dep = movementAt(v, code) === "DEP";
  const connecting = dep ? (hasSectors(v) ? sectorTotal(v) : num(v.pax_transit)) : 0;
  // Point-to-point (SAARC) passengers pay OW/FATT at the SAARC rate. Infants are not head-counted: they are not in the POB.
  const p2p = dep ? Math.max(0, num(v.pax_pob) - connecting) : 0;
  return { connecting, p2p, fee: dep ? p2p + num(v.pax_infant) : 0 };
}
/** Transit (DT) is the total of the sectors; the OW/FATT lines follow the point-to-point and connecting passengers,
 * unless the station changed the quantity, removed the line, marked it not used or typed an amount. */
function withSplit(before: Values, after: Values, code: string): Values {
  if (!TRANSIT_SECTORS[code]) return after;
  let next = hasSectors(after) ? { ...after, pax_transit: String(sectorTotal(after)) } : after;
  const was = passengerSplit(before, code), now = passengerSplit(next, code);
  if (was.p2p === now.p2p && was.connecting === now.connecting && was.fee === now.fee) return next;
  const services = { ...next.services };
  for (const c of SPLIT_LINES) {
    if (!(c in services) || next.not_used.includes(c) || c in next.amounts) continue;
    const [w, n] = P2P_LINES.includes(c) ? [was.p2p, now.p2p] : FEE_LINES.includes(c) ? [was.fee, now.fee] : [was.connecting, now.connecting];
    if (num(services[c]) === w) services[c] = fmtQty(n);
  }
  next = { ...next, services };
  return next;
}
const NO_ATB_STATIONS = ["DOH", "KUL", "DXB", "DMM", "RUH", "DAC"];
/** Stations that record passengers as Nepali / foreigner / transit / infant; the others record the total POB only. */
const PAX_SPLIT_STATIONS = ["KTM", "PHH"];
const PAX_PARTS: (keyof Values)[] = ["pax_nepali", "pax_foreign", "pax_transit", "pax_infant"];
/** Total POB at a split station: Nepali + Foreigner + Transit (DT) + Infant; blank while none of them is typed. */
const withTotal = (v: Values): Values => {
  const typed = PAX_PARTS.filter((k) => String(v[k] ?? "").trim() !== "");
  return { ...v, pax_pob: typed.length ? String(typed.reduce((t, k) => t + num(String(v[k])), 0)) : "" };
};
/** Stations that record passengers as SAARC / outside SAARC / infant (their departure taxes differ by destination). */
const SAARC_STATIONS = ["DAC"];

/** Stations whose invoice is for the departing flight: every service is recorded on the departure; the arrival
 * carries only the cargo it brought in. */
const SERVICES_ON_DEPARTURE = ["KTM", "PHH"];
const arrivalCargoOnly = (v: Pick<Values, "route_from" | "route_to">, code: string) =>
  SERVICES_ON_DEPARTURE.includes(code) && movementAt(v, code) === "ARR";

/** A station checked against two invoices (the airport's and the ground handler's) shows one of them at a time. */
type Kind = "AIRPORT" | "GROUND_HANDLING";
const KIND_LABEL: Record<Kind, string> = { AIRPORT: "1. Airport Services", GROUND_HANDLING: "2. Ground Handling Services" };
/** Dhaka's airport invoice is CAAB's taxes: ground handling comes first there, then CAAB Tax. */
const KIND_LABELS_AT: Record<string, [Kind, string][]> = {
  DAC: [["GROUND_HANDLING", "1. Ground Handling Services"], ["AIRPORT", "2. CAAB Tax"]],
};
const kindLabels = (code: string): [Kind, string][] => KIND_LABELS_AT[code] ?? (Object.entries(KIND_LABEL) as [Kind, string][]);
let lastKind: Kind = "AIRPORT";      // the choice is kept while moving between the segments of a round trip
function useKind(services: StationService[]) {
  const [kind, set] = useState<Kind>(lastKind);
  const two = services.some((s) => s.invoice_kind === "AIRPORT") && services.some((s) => s.invoice_kind === "GROUND_HANDLING");
  const inKind = (s: StationService) => !two || !s.invoice_kind || s.invoice_kind === kind;
  return { two, kind, inKind, setKind: (k: Kind) => { lastKind = k; set(k); } };
}
function KindPicker({ id, kind, onChange, counts, code }: { id: string; kind: Kind; onChange: (k: Kind) => void; counts: Record<Kind, number>; code: string }) {
  return (
    <div className="filter"><label htmlFor={id}>Handling services</label>
      <select id={id} value={kind} onChange={(e) => onChange(e.target.value as Kind)}>
        {kindLabels(code).map(([k, label]) => <option key={k} value={k}>{label}{counts[k] ? ` (${counts[k]} used)` : ""}</option>)}
      </select></div>
  );
}

export default function StationLog() {
  const me = useMe();
  const toast = useToast();
  const qc = useQueryClient();
  const editable = can(me, "flight_log.edit");
  const canVerify = can(me, "flight_log.verify");
  const showCost = can(me, "costs.view");
  // Home links open a given station and day: ?station=<id>&date=YYYY-MM-DD
  const [params] = useSearchParams();
  const [stationId, setStationId] = useState(() => me.stations.find((s) => s.id === params.get("station"))?.id ?? me.stations[0]?.id ?? "");
  const station = me.stations.find((s) => s.id === stationId);
  const linked = params.get("date");
  const initialTo = linked && /^\d{4}-\d{2}-\d{2}$/.test(linked) ? linked : station ? todayIn(station.timezone) : "";
  const [period, setPeriod] = useState(() => ({ from: linked ? initialTo : shiftDate(initialTo, -6), to: initialTo }));
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [filter, setFilter] = useState<Filter>("OPEN");
  const [sector, setSector] = useState("");
  const [banner, setBanner] = useState("");
  const [importOpen, setImportOpen] = useState(false);
  const [returnOpen, setReturnOpen] = useState(false);
  const [verifyIds, setVerifyIds] = useState<string[] | null>(null);
  const [reasonFor, setReasonFor] = useState<Row[] | null>(null);
  const [returning, setReturning] = useState<Row | null>(null);
  const [usedOf, setUsedOf] = useState<string | null>(null);
  // The service sheet: one flight, or several (e.g. both legs of a round trip) shown as segments.
  const [sheetKeys, setSheetKeys] = useState<string[]>([]);
  const [sheetIndex, setSheetIndex] = useState(0);
  // Several flights open on their total (index -1): a round trip is worked out together.
  const openSheet = (keys: string[]) => { setSheetKeys(keys); setSheetIndex(keys.length > 1 ? -1 : 0); };
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const focusNext = useRef<string | null>(null);
  const tableRef = useRef<HTMLTableElement>(null);

  // the flight search waits until typing pauses
  useEffect(() => { const t = setTimeout(() => setQuery(search.trim()), 350); return () => clearTimeout(t); }, [search]);

  const listKey = ["flight-logs", stationId, period.from, period.to, query];
  const fetchList = () => api.get<PeriodData>("/flight-logs" + qs({ station_id: stationId, date_from: period.from, date_to: period.to, q: query }));
  const list = useQuery({ queryKey: listKey, enabled: !!stationId && !!period.from && !!period.to, queryFn: fetchList });
  const dirtyRows = rows.filter((r) => r.dirty && !isBlank(r));
  const dirtyCount = dirtyRows.length;
  const locked = (_r: Row) => !editable;

  // Server data replaces the grid only when it arrives; unsaved edits are never overwritten by a background refetch.
  useEffect(() => {
    if (list.data) {
      // A saved flight that is being edited keeps the edits; everything else takes the server's copy.
      setRows((current) => {
        const editing = new Map(current.filter((r) => r.id && r.dirty).map((r) => [r.id!, r]));
        return [...list.data.rows.map((r) => {
          const mine = editing.get(r.id);
          return mine && mine.version === r.version ? mine : fromServer(r);
        }), ...current.filter((r) => !r.id && !isBlank(r))];
      });
      setBanner("");
      setSelected((sel) => new Set([...sel].filter((k) => list.data.rows.some((r) => r.id === k) || k.startsWith("new-"))));
    }
  }, [list.data]);

  useEffect(() => {
    if (!focusNext.current) return;
    const el = tableRef.current?.querySelector<HTMLElement>(focusNext.current);
    if (el) { el.focus(); if (el instanceof HTMLInputElement) el.select(); }
    focusNext.current = null;
  });

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirtyCount) e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirtyCount]);

  // Ctrl+S saves from anywhere on the page, not only while a grid cell has focus.
  const saveRef = useRef(() => undefined as void);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); saveRef.current(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const st = list.data?.station;
  const code = station?.code ?? "";
  const contracted = list.data?.services ?? [];
  const adjustments = list.data?.adjustments ?? [];
  const aircraft = list.data?.aircraft ?? [];
  const byCode = useMemo(() => new Map(contracted.map((s) => [s.code, s])), [contracted]);
  const cargoServices = contracted.filter(isCargo);
  const paxSplit = PAX_SPLIT_STATIONS.includes(code);
  const saarc = SAARC_STATIONS.includes(code);
  const twoInvoices = contracted.some((s) => s.invoice_kind === "AIRPORT") && contracted.some((s) => s.invoice_kind === "GROUND_HANDLING");
  const exportPeriod = (k: "" | Kind) => {
    const what = k === "AIRPORT" ? "airport services" : k ? "ground handling services" : "all services";
    toast(`Downloading the ${what} of ${period.from} to ${period.to}…`);
    saveBlob("/flight-logs/export" + qs({ station_id: stationId, date_from: period.from, date_to: period.to, ...(k ? { kind: k } : {}) }),
             `flight-log-${code}${k === "AIRPORT" ? "-airport" : k ? "-ground-handling" : ""}-${period.from}-${period.to}.xlsx`)
      .catch((e) => toast(`Export failed: ${e.message}`, "bad"));
  };
  const forAircraft = (v: Values) => {
    const mtow = num(v.mtow_kg) || aircraft.find((a) => a.registration === v.aircraft_reg)?.mtow_kg || 0;
    return contracted.map((s) => weightRate(s, mtow));
  };
  const today = st?.local_today ?? (station ? todayIn(station.timezone) : "");
  const recordTimes = st?.record_times ?? true;

  const leaveGuard = () => !dirtyCount || window.confirm(`${dirtyCount} unsaved row(s) will be lost. Continue?`);
  const changePeriod = (from: string, to: string) => {
    if (!from || !to || !leaveGuard()) return;
    setRows((rs) => rs.filter((r) => r.id)); // unsaved new rows go with the old period
    setPeriod(from <= to ? { from, to } : { from: to, to: from });
  };
  const changeStation = (id: string) => {
    if (!leaveGuard()) return;
    setRows([]);
    setSelected(new Set());
    setStationId(id);
    const t = todayIn(me.stations.find((s) => s.id === id)!.timezone);
    setPeriod({ from: shiftDate(t, -6), to: t });
  };

  const patchRow = (key: string, fn: (v: Values) => Values, clear?: string) => setRows((rs) => rs.map((r) => {
    if (r.key !== key) return r;
    const errors = { ...r.errors };
    if (clear) delete errors[clear];
    return { ...r, values: fn(r.values), errors, dirty: true };
  }));

  /** Cargo in/out puts the weight on the cargo charge line by itself (general cargo unless another cargo
   * line is already there); a quantity the station changed by hand is left alone. */
  const withCargo = (before: Values, after: Values): Values => {
    if (!cargoServices.length) return after;
    const was = num(before.cargo_in_kg) + num(before.cargo_out_kg);
    const now = num(after.cargo_in_kg) + num(after.cargo_out_kg);
    const present = cargoServices.filter((s) => num(after.services[s.code] ?? "") > 0 && !after.not_used.includes(s.code));
    if (present.length === 0) {
      if (now <= 0) return after;
      return { ...after, services: { ...after.services, [cargoServices[0].code]: fmtQty(now) } };
    }
    if (present.length === 1 && num(after.services[present[0].code]) === was) {
      const services = { ...after.services };
      if (now > 0) services[present[0].code] = fmtQty(now);
      else delete services[present[0].code];
      return { ...after, services };
    }
    return after;
  };
  /** Total POB of a departing flight goes onto the per-departing-passenger charges by itself; a quantity the
   * station changed by hand, or a line it removed or marked not used, is left alone. */
  const paxServices = contracted.filter(followsPob);
  const withPob = (before: Values, after: Values): Values => {
    if (!paxServices.length) return after;
    const was = movementAt(before, code) === "DEP" ? num(before.pax_pob) : 0;
    const now = movementAt(after, code) === "DEP" ? num(after.pax_pob) : 0;
    if (was === now) return after;
    const services = { ...after.services };
    for (const s of paxServices) {
      if (!(s.code in services) || after.not_used.includes(s.code) || s.code in after.amounts) continue;
      // A line still at 0 has not been filled in yet: it takes the POB too.
      if (num(services[s.code]) === was || num(services[s.code]) === 0) services[s.code] = fmtQty(now);
    }
    return { ...after, services };
  };
  const update = (key: string, field: keyof Values, value: string) => patchRow(key, (v) => {
    let next = { ...v, [field]: value } as Values;
    if (field === "aircraft_reg") next.aircraft_type = aircraft.find((a) => a.registration === value)?.aircraft_type ?? "";
    if (field === "departure_date" && (!v.arrival_date || v.arrival_date === v.departure_date || v.arrival_date < value)) next.arrival_date = value;
    if (field === "cargo_in_kg" || field === "cargo_out_kg") next = withCargo(v, next);
    // Outside SAARC typed in the grid replaces any transit entered earlier by onward sector.
    if (field === "pax_transit" && hasSectors(v)) next = { ...next, transit_sectors: {} };
    // Nepali + Foreigner + Transit (DT) + Infant make the Total POB: it is worked out as they are typed (it can still be overtyped).
    const parts = paxSplit && PAX_PARTS.includes(field);
    if (parts) next = withTotal(next);
    if (parts || field === "pax_pob" || field === "route_from" || field === "route_to") next = withPob(v, next);
    if (parts || field === "pax_pob" || field === "route_from" || field === "route_to" || field === "pax_transit" || field === "pax_infant") next = withSplit(v, next, code);
    return next;
  }, field);

  const defaultDay = period.to > today ? today : period.to;
  const addRows = (values: Values[], col = "flight_number") => {
    const made = values.map(newRow);
    setRows((rs) => [...rs, ...made]);
    setFilter("OPEN");
    focusNext.current = `[data-row="${made[0].key}"][data-col="${col}"]`;
    return made;
  };
  /** A new Kathmandu flight already lists the usual services at quantity 0; the station fills in the quantities. */
  const withDefaults = (v: Values): Values => {
    const filled = { ...v, services: { ...Object.fromEntries(contracted.filter((s) => s.preselected).map((s) => [s.code, "0"])), ...v.services } };
    return withPob({ ...filled, pax_pob: "" }, withCargo({ ...v, cargo_in_kg: "", cargo_out_kg: "" }, filled));
  };
  const addRow = (col = "flight_number") => addRows([withDefaults(blankValues(defaultDay))], col);
  const openServices = () => {
    if (chosen.length) openSheet(chosen.map((r) => r.key));
  };
  /** The return leg of a flight, filled in from it: paired flight number (H9757 -> H9758), sector reversed,
   * same aircraft and type of flight, departing on the day the first leg arrives. */
  const addReturn = (r: Row) => {
    const out = r.values;
    const day = out.arrival_date || out.departure_date || defaultDay;
    const made = addRows([withDefaults({
      ...blankValues(day), flight_number: returnFlightNo(out.flight_number), route_from: out.route_to || (out.route_from === code ? "" : code),
      route_to: out.route_from || code, aircraft_reg: out.aircraft_reg, aircraft_type: out.aircraft_type, flight_type: out.flight_type,
    })]);
    setSelected(new Set(made.map((x) => x.key)));
    toast(`Return leg ${returnFlightNo(out.flight_number) || ""} added below: check its dates, then add its services.`);
  };

  const toPayload = (r: Row, reason?: string) => ({ ...r.values, id: r.id, version: r.version, edit_reason: r.id ? reason ?? "" : "" });

  /** Save every changed row. An already saved flight that changed needs a reason (asked first). */
  const save = useMutation({
    mutationFn: async (reason?: string) => {
      const dirty = rows.filter((r) => r.dirty && !isBlank(r));
      if (!dirty.length) return { saved: 0 };
      try {
        await api.put("/flight-logs/bulk", { station_id: stationId, rows: dirty.map((r) => toPayload(r, reason)) });
      } catch (e) {
        const err = e as ApiError;
        const rowErrors: RowError[] | undefined = err.data?.row_errors;
        if (err.status === 422 && rowErrors) {
          // Keep everything typed; only attach the messages to the rows concerned.
          setRows((rs) => rs.map((r) => {
            const i = dirty.findIndex((d) => d.key === r.key);
            if (i < 0) return r;
            const errors: Record<string, string> = {};
            for (const re of rowErrors.filter((x) => x.index === i)) errors[re.field] = errors[re.field] ? `${errors[re.field]} ${re.message}` : re.message;
            return { ...r, errors };
          }));
          const first = rowErrors[0];
          focusNext.current = `[data-row="${dirty[first.index].key}"][data-col="${first.field}"]`;
          // Service and flight-detail problems are fixed in the service sheet: open it on that flight.
          if (first.field.startsWith("services.") || ["flight_type", "mtow_kg", "atb", "one_leg_load"].includes(first.field))
            openSheet([dirty[first.index].key]);
        }
        throw err;
      }
      // Rows that were new are now in the list from the server; drop the local copies.
      setRows((rs) => rs.filter((r) => r.id || !dirty.some((d) => d.key === r.key))
        .map((r) => (dirty.some((d) => d.key === r.key) ? { ...r, dirty: false, errors: {} } : r)));
      return { saved: dirty.length };
    },
    onSuccess: async ({ saved }) => {
      await qc.invalidateQueries({ queryKey: ["flight-logs", stationId] });
      if (saved) toast(`${saved} flight(s) saved.`);
    },
    onError: (e) => setBanner((e as Error).message),
  });
  const startSave = () => {
    if (!editable || save.isPending || !dirtyCount) return;
    const edited = dirtyRows.filter((r) => r.id);
    if (edited.length) setReasonFor(edited);
    else save.mutate(undefined);
  };
  saveRef.current = startSave;

  const verify = useMutation({
    mutationFn: async ({ ids, name }: { ids: string[]; name: string }) => {
      await api.post("/flight-logs/verify", { ids, verified_by_name: name });
      return ids.length;
    },
    onSuccess: async (n) => {
      await qc.invalidateQueries({ queryKey: ["flight-logs", stationId] });
      setSelected(new Set());
      toast(`${n} flight(s) verified.`);
    },
  });
  /** "Verify by": the flights must be saved first, so their ids exist and what is verified is what is stored. */
  const askVerify = (keys: string[]) => {
    const chosen = rows.filter((r) => keys.includes(r.key));
    if (chosen.some((r) => r.dirty && !isBlank(r) || !r.id)) {
      setBanner("Save your changes first, then verify.");
      return;
    }
    const ids = chosen.filter((r) => r.status !== "VERIFIED").map((r) => r.id!);
    if (!ids.length) { setBanner("The chosen flights are already verified."); return; }
    setVerifyIds(ids);
  };

  const remove = async (r: Row) => {
    if (r.id) {
      if (!window.confirm(`Delete ${r.values.flight_number}? It has not been verified.`)) return;
      try { await api.del(`/flight-logs/${r.id}`); toast("Flight deleted."); await qc.invalidateQueries({ queryKey: ["flight-logs", stationId] }); }
      catch (e) { toast((e as Error).message, "bad"); return; }
    }
    setRows((rs) => rs.filter((x) => x.key !== r.key));
  };

  const counts = useMemo(() => {
    const c: Record<Filter, number> = { OPEN: 0, VERIFIED: 0, RETURNED: 0 };
    for (const r of rows) c[r.status === "VERIFIED" ? "VERIFIED" : r.status === "RETURNED" ? "RETURNED" : "OPEN"] += 1;
    return c;
  }, [rows]);
  const sectorOf = (r: Row) => (r.values.route_from && r.values.route_to ? `${r.values.route_from}-${r.values.route_to}` : "");
  const sectors = [...new Set(rows.map(sectorOf).filter(Boolean))].sort();
  const filtered = rows.filter((r) => (filter === "OPEN" ? r.status === "DRAFT" || r.status === "SUBMITTED" : r.status === filter))
    .filter((r) => !sector || !r.id || sectorOf(r) === sector);
  // A return flight sits right under its outbound leg, with the round trip's totals below the pair.
  const partner = new Map<string, string>();
  for (const a of filtered) {
    if (partner.has(a.key)) continue;
    const b = filtered.find((x) => x.key !== a.key && !partner.has(x.key) && isReturnPair(a.values, x.values));
    if (b) { partner.set(a.key, b.key); partner.set(b.key, a.key); }
  }
  const visible: Row[] = [];
  for (const r of filtered) {
    if (visible.includes(r)) continue;
    visible.push(r);
    const p = partner.get(r.key);
    const other = p ? filtered.find((x) => x.key === p) : undefined;
    if (other && !visible.includes(other)) visible.push(other);
  }
  const chosen = rows.filter((r) => selected.has(r.key));
  const chosenTotals = useMemo(() => {
    const t: Record<string, number> = {};
    for (const r of chosen) for (const [cur, v] of Object.entries(r.cost_totals ?? {})) t[cur] = (t[cur] ?? 0) + Number(v);
    return Object.entries(t).map(([cur, v]) => `${cur} ${money(String(v))}`).join(" + ");
  }, [chosen]);
  const allVisibleChosen = visible.length > 0 && visible.every((r) => selected.has(r.key));
  const toggle = (key: string, on: boolean) => setSelected((s) => { const n = new Set(s); if (on) n.add(key); else n.delete(key); return n; });

  const onKeyDown = (e: React.KeyboardEvent<HTMLTableElement>) => {
    const t = e.target as HTMLElement;
    const rowKey = t.dataset.row, col = t.dataset.col;
    if (!rowKey || !col) return;
    const keys = visible.map((r) => r.key);
    const i = keys.indexOf(rowKey);
    const go = (k: string) => { focusNext.current = `[data-row="${k}"][data-col="${col}"]`; setRows((rs) => [...rs]); };
    if (e.key === "Enter" || (e.key === "ArrowDown" && t.tagName !== "SELECT")) {
      e.preventDefault();
      if (i < keys.length - 1) go(keys[i + 1]);
      else if (editable && e.key === "Enter") addRow(col);
    } else if (e.key === "ArrowUp" && t.tagName !== "SELECT" && i > 0) {
      e.preventDefault();
      go(keys[i - 1]);
    }
  };

  if (!me.stations.length) return <Denied what="any station" />;
  const sheetRows = sheetKeys.map((k) => rows.find((r) => r.key === k)).filter((r): r is Row => !!r);
  const showTotal = sheetRows.length > 1 && sheetIndex < 0;
  const sheetRow = showTotal ? null : sheetRows[Math.max(0, Math.min(sheetIndex, sheetRows.length - 1))] ?? null;
  const isRoundTrip = sheetRows.length === 2 && isReturnPair(sheetRows[0].values, sheetRows[1].values);
  const totalLabel = isRoundTrip ? "Round trip total" : `Total of ${sheetRows.length} flights`;
  const segmentTabs = sheetRows.length > 1 ? (
    <div className="tabs segment-tabs" role="group" aria-label="Segments">
      <button aria-pressed={sheetIndex < 0} onClick={() => setSheetIndex(-1)}>{totalLabel}</button>
      {sheetRows.map((r, i) => (
        <button key={r.key} aria-pressed={sheetIndex === i} onClick={() => setSheetIndex(i)}>
          Segment {i + 1}: {r.values.flight_number || "new"} {r.values.route_from}–{r.values.route_to}
        </button>
      ))}
    </div>) : null;
  const cols = (recordTimes ? 22 : 20) - (paxSplit ? 0 : 4) + (saarc ? 3 : 0);

  const cell = (r: Row, field: keyof Values, opts: { numeric?: boolean; width?: number; label: string; max?: number; upper?: boolean; placeholder?: string; readOnly?: string }) => (
    <input data-row={r.key} data-col={field} value={String(r.values[field] ?? "")} readOnly={locked(r) || !!opts.readOnly} maxLength={opts.max ?? 12}
           inputMode={opts.numeric ? "decimal" : undefined} className={opts.numeric ? "n" : undefined} placeholder={opts.placeholder}
           style={{ width: opts.width }} aria-label={`${opts.label}, ${r.values.flight_number || "new flight"}`}
           aria-invalid={r.errors[field] ? true : undefined} title={r.errors[field] ?? opts.readOnly}
           onChange={(e) => update(r.key, field, opts.upper ? e.target.value.toUpperCase() : e.target.value)} />
  );
  const dateCell = (r: Row, field: "departure_date" | "arrival_date", label: string) => (
    <input type="date" data-row={r.key} data-col={field} value={r.values[field]} readOnly={locked(r)} max={field === "departure_date" ? today : shiftDate(today, 2)}
           aria-label={`${label}, ${r.values.flight_number || "new flight"}`} aria-invalid={r.errors[field] ? true : undefined} title={r.errors[field]}
           onChange={(e) => update(r.key, field, e.target.value)} style={{ width: 138 }} />
  );

  return (
    <>
      <div className="station-head">
        <div className="station-id">
          <span className="station-code" data-testid="station-code">{[...(station?.code ?? "")].map((ch, i) => (
            <span key={`${stationId}-${i}`} className="flap" style={{ animationDelay: `${i * 110}ms` }}>{ch}</span>))}</span>
          <span>{station?.name}</span>
        </div>
        <div className="station-facts">
          <div className="fact">
            <span className="fact-label" id="period-label">Period (station date)</span>
            <span style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }} role="group" aria-labelledby="period-label">
              <label className="sr-only" htmlFor="period-from">From</label>
              <input id="period-from" type="date" value={period.from} max={today} onChange={(e) => changePeriod(e.target.value, period.to)} />
              <span aria-hidden="true">to</span>
              <label className="sr-only" htmlFor="period-to">To</label>
              <input id="period-to" type="date" value={period.to} max={today} onChange={(e) => changePeriod(period.from, e.target.value)} />
              <button className="btn btn-quiet" onClick={() => changePeriod(today, today)}>Today</button>
              <button className="btn btn-quiet" onClick={() => changePeriod(shiftDate(today, -6), today)}>Last 7 days</button>
              <button className="btn btn-quiet" onClick={() => changePeriod(today.slice(0, 8) + "01", today)}>This month</button>
            </span>
            <span className="muted" data-testid="period-text">{shortDate(period.from)} to {shortDate(period.to)}</span>
          </div>
          <div className="fact">
            <label className="fact-label" htmlFor="flight-search">Flight number</label>
            <input id="flight-search" type="search" placeholder="e.g. H9541, H9542" maxLength={200} style={{ width: 190 }}
                   title="Several flight numbers can be entered, separated by commas or spaces"
                   value={search} onChange={(e) => setSearch(e.target.value.toUpperCase())} />
          </div>
          <div className="fact">
            <span className="fact-label">Time zone</span>
            <span className="fact-value" data-testid="station-tz">{station?.timezone.replace("_", " ")} {st ? `(${st.utc_offset})` : ""}</span>
          </div>
          <div className="fact">
            <label className="fact-label" htmlFor="station-select">Station</label>
            <select id="station-select" value={stationId} onChange={(e) => changeStation(e.target.value)}>
              {me.stations.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name}</option>)}
            </select>
          </div>
          <div className="fact">
            <label className="fact-label" htmlFor="sector-select">Sector</label>
            <span style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <select id="sector-select" value={sector} onChange={(e) => setSector(e.target.value)}>
                <option value="">All sectors</option>
                {[...new Set([...sectors, sector].filter(Boolean))].map((x) => <option key={x} value={x}>{x.replace("-", " – ")}</option>)}
              </select>
              <span className="crosscheck-note" role="note">
                <strong>Note*</strong> Kindly crosscheck the handling agent's charge note before entering the details in the system.
              </span>
            </span>
          </div>
        </div>
      </div>

      <p className="guide">
        {!editable ? "You can view the flight log. Station staff enter it and verify the services used."
          : <>Add each flight with its dates and route (one end is {code}). Press <strong>Add return</strong> on a flight to add its return leg filled in. Tick flights on the left, then press <strong>Add services</strong> at the foot of the table
            (one flight opens its services; several get the same service). Then press <strong>Verify by</strong> and type the name of the person who checked them.
            A saved flight can still be corrected: you will be asked for the reason.</>}
      </p>
      {banner && <div className="notice notice-bad" role="alert">{banner}</div>}
      {list.data && contracted.length === 0 && (
        <div className="notice" role="status">
          No contract services are in force at {code}, so no services can be recorded. The contract team enters the contract and its rates.
        </div>
      )}

      <div className="panel">
        <div className="page-head" style={{ margin: 0 }}>
          <div className="tabs" role="group" aria-label="Filter flights by status" style={{ border: 0, background: "none" }}>
            {(Object.keys(FILTER_LABEL) as Filter[]).map((f) => (
              <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>
                {FILTER_LABEL[f]}<span className="count">{counts[f]}</span>
              </button>
            ))}
          </div>
          <div className="toolbar" style={{ padding: "6px 10px" }}>
            {dirtyCount > 0 && <span className="status status-warn" role="status"><span className="status-mark" aria-hidden="true" />{dirtyCount} unsaved</span>}
            {twoInvoices ? (
              // Choosing an option downloads that export straight away.
              <select aria-label="Export period" className="btn" value="" style={{ minHeight: 0 }}
                      onChange={(e) => { const k = e.target.value; if (k) exportPeriod(k === "ALL" ? "" : k as Kind); }}>
                <option value="">Export period…</option>
                <option value="ALL">All services</option>
                {kindLabels(code).map(([k, label]) => <option key={k} value={k}>{label.replace(/^\d\.\s*/, "")}</option>)}
              </select>
            ) : <button className="btn" onClick={() => exportPeriod("")}>Export period</button>}
            {can(me, "admin") && <Link className="btn" to={`/station/summary?station=${stationId}&from=${period.from}&to=${period.to}`}
              title="The flight log of these dates laid out like the handling agent's invoice, reconciled with the invoice uploaded">Invoice reconciliation</Link>}
            {!can(me, "admin") && TRANSIT_SECTORS[code] && <Link className="btn" to={`/station/transit-check?station=${stationId}&month=${period.from.slice(0, 7)}`}
              title="CAAB's passenger taxes reconciled with the flight log">Invoice reconciliation</Link>}
            {editable && <>
              <button className="btn" onClick={() => dirtyCount ? setBanner("Save your unsaved rows before importing, so the import does not replace them.") : setImportOpen(true)}>Import Excel</button>
              <button className="btn" onClick={() => addRow()}>Add flight</button>
              <button className="btn" onClick={() => setReturnOpen(true)}>Add return flight</button>
              <button className="btn btn-primary" onClick={startSave} disabled={!dirtyCount || save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>
            </>}
          </div>
        </div>
        {chosen.length > 0 && (
          <div className="selection-bar" role="region" aria-label="Selected flights">
            <strong>{chosen.length} flight(s) selected</strong>
            {chosenTotals && <span>Amount of the saved ones: <strong data-testid="selected-total">{chosenTotals}</strong></span>}
            {editable && <button className="btn" onClick={openServices} disabled={!contracted.length}>Add services</button>}
            {canVerify && <button className="btn btn-primary" onClick={() => askVerify(chosen.map((r) => r.key))}>Verify by…</button>}
            {showCost && <button className="btn" onClick={() => {
              if (chosen.some((r) => !r.id || r.dirty)) { setBanner("Save the ticked flights first, then download their invoice."); return; }
              saveBlob("/flight-logs/invoice.pdf" + qs({ station_id: stationId, ids: chosen.map((r) => r.id).join(",") }),
                       `charges-${code}-${period.from}-${period.to}.pdf`).catch((e) => toast(e.message, "bad"));
            }}>Download invoice (PDF)</button>}
            <button className="btn btn-quiet" onClick={() => setSelected(new Set())}>Clear selection</button>
          </div>
        )}

        {list.isPending ? <Loading label="Loading flight log" /> : list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : (
          <>
            <div className="table-wrap">
              <table className="grid entry" ref={tableRef} onKeyDown={onKeyDown} aria-label={`Flight log for ${code}, ${period.from} to ${period.to}`}>
                <thead>
                  <tr>
                    <th><input type="checkbox" aria-label="Select all flights shown" checked={allVisibleChosen} style={{ minHeight: 0 }}
                               onChange={(e) => setSelected(e.target.checked ? new Set(visible.map((r) => r.key)) : new Set())} /></th>
                    <th>Status</th><th>Flight</th><th>Departure date</th><th>Arrival date</th><th>Departure from</th><th>Arrival in</th>
                    <th>Registration</th><th>Type</th>
                    {recordTimes && <><th>Scheduled (local)</th><th>Actual (local)</th></>}
                    {paxSplit && <><th className="num pob">Nepali</th><th className="num pob">Foreigner</th><th className="num pob">Transit<br /><span style={{ fontWeight: 400 }}>(DT)</span></th>
                    <th className="num pob">Infant</th></>}<th className="num pob">Total<br /><span style={{ fontWeight: 400 }}>POB</span></th>
                    {saarc && <><th className="num pob">SAARC</th><th className="num pob">Outside<br /><span style={{ fontWeight: 400 }}>SAARC</span></th>
                      <th className="num pob">Infant</th></>}
                    <th className="num">Cargo in<br /><span style={{ fontWeight: 400 }}>kg</span></th>
                    <th className="num">Cargo out<br /><span style={{ fontWeight: 400 }}>kg</span></th>
                    <th>Services</th>{showCost && <th className="num">Amount</th>}<th>Remarks</th><th><span className="sr-only">Row actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((r) => {
                    const errs = Object.entries(r.errors).filter(([f]) => f !== "edit_reason").map(([, m]) => m);
                    const used = Object.entries(r.values.services).filter(([c, q]) => q && Number(q) !== 0 && !r.values.not_used.includes(c));
                    const mv = movementAt(r.values, code);
                    return (
                      <Fragment key={r.key}>
                        <tr className={`${locked(r) ? "locked" : ""} ${r.dirty && !isBlank(r) ? "dirty" : ""}`}>
                          <td className="cell-static"><input type="checkbox" checked={selected.has(r.key)} style={{ minHeight: 0 }}
                                                             aria-label={`Select ${r.values.flight_number || "new flight"}`} onChange={(e) => toggle(r.key, e.target.checked)} /></td>
                          <td className="cell-static">
                            <Status value={r.status === "VERIFIED" ? "FLIGHT_VERIFIED" : r.status} label={!r.id ? "New" : r.status === "DRAFT" || r.status === "SUBMITTED" ? "Not verified" : undefined} />
                            {r.status === "VERIFIED" && r.verified_by_name && <div className="utc">by {r.verified_by_name}</div>}
                          </td>
                          <td>{cell(r, "flight_number", { label: "Flight number", width: 78, max: 8, upper: true })}
                            <div className="utc">{mv === "ARR" ? "Arrival" : mv === "DEP" ? "Departure" : ""}</div></td>
                          <td>{dateCell(r, "departure_date", "Departure date")}</td>
                          <td>{dateCell(r, "arrival_date", "Arrival date")}</td>
                          <td>{cell(r, "route_from", { label: "Departure from", width: 64, max: 4, upper: true, placeholder: code })}</td>
                          <td>{cell(r, "route_to", { label: "Arrival in", width: 64, max: 4, upper: true, placeholder: "DOH" })}</td>
                          <td>
                            <select data-row={r.key} data-col="aircraft_reg" value={r.values.aircraft_reg} disabled={locked(r)} style={{ width: 104 }}
                                    aria-label={`Registration, ${r.values.flight_number || "new flight"}`} aria-invalid={r.errors.aircraft_reg ? true : undefined}
                                    onChange={(e) => update(r.key, "aircraft_reg", e.target.value)}>
                              <option value="">Choose</option>
                              {aircraft.map((a) => <option key={a.registration} value={a.registration}>{a.registration}</option>)}
                              {r.values.aircraft_reg && !aircraft.some((a) => a.registration === r.values.aircraft_reg) &&
                                <option value={r.values.aircraft_reg}>{r.values.aircraft_reg}</option>}
                            </select>
                          </td>
                          <td className="cell-static" data-testid="aircraft-type">{r.values.aircraft_type}</td>
                          {recordTimes && <>
                            <td>{cell(r, "scheduled_local", { label: "Scheduled local time, HH:MM", width: 100, max: 5 })}
                              <div className="utc">{st ? toUtc(r.values.scheduled_local, st.utc_offset) : ""}</div></td>
                            <td>{cell(r, "actual_local", { label: "Actual local time, HH:MM", width: 100, max: 5 })}
                              <div className="utc">{st ? toUtc(r.values.actual_local, st.utc_offset) : ""}</div></td>
                          </>}
                          {paxSplit && <>
                            <td>{cell(r, "pax_nepali", { label: "Nepali", numeric: true, width: 58, max: 3 })}</td>
                            <td>{cell(r, "pax_foreign", { label: "Foreigner", numeric: true, width: 58, max: 3 })}</td>
                            <td>{cell(r, "pax_transit", { label: "Transit (DT)", numeric: true, width: 58, max: 3,
                              readOnly: hasSectors(r.values) ? "The total of the transit passengers by onward sector, entered in the flight's services" : undefined })}</td>
                            <td>{cell(r, "pax_infant", { label: "Infant", numeric: true, width: 58, max: 3 })}</td>
                          </>}
                          <td>{cell(r, "pax_pob", { label: "Total POB", numeric: true, width: 64, max: 3 })}</td>
                          {saarc && <>
                            {(() => {
                              const dep = movementAt(r.values, code) === "DEP";
                              const worked = dep && r.values.pax_pob ? String(passengerSplit(r.values, code).p2p) : "";
                              const typed = r.values.pax_saarc.trim();
                              const off = dep && typed !== "" && worked !== "" && typed !== worked;
                              return <td data-testid="saarc" className={off ? "cell-off" : undefined}>{dep ? cell(r, "pax_saarc", {
                                label: "SAARC", numeric: true, width: 58, max: 3, placeholder: worked,
                                readOnly: undefined }) : null}
                                {off && <span className="sr-only">Typed {typed}; Total POB less outside SAARC is {worked}.</span>}</td>;
                            })()}
                            <td>{cell(r, "pax_transit", { label: "Outside SAARC", numeric: true, width: 64, max: 3 })}</td>
                            <td>{cell(r, "pax_infant", { label: "Infant", numeric: true, width: 58, max: 3 })}</td>
                          </>}
                          <td>{cell(r, "cargo_in_kg", { label: "Cargo in, kg", numeric: true, width: 78, max: 9 })}</td>
                          <td>{cell(r, "cargo_out_kg", { label: "Cargo out, kg", numeric: true, width: 78, max: 9 })}</td>
                          <td className="cell-static muted" data-testid="row-services">
                            {used.length || r.values.not_used.length
                              ? <button className="btn-link" onClick={() => setUsedOf(r.key)}
                                        aria-label={`Show the services of ${r.values.flight_number || "this flight"}`}>
                                  {`${used.length} used${r.values.not_used.length ? `, ${r.values.not_used.length} not used` : ""}`}</button>
                              : "—"}
                          </td>
                          {showCost && (
                            <td className="num cell-static" data-testid="row-amount">
                              {r.dirty ? <span className="muted" title="Save to update">…</span> : r.amount || "—"}
                              {!r.dirty && r.amount_draft && <span className="muted" title="Uses a rate the contract team has not approved yet"> *</span>}
                            </td>
                          )}
                          <td>{cell(r, "remarks", { label: "Remarks", width: 150, max: 300 })}</td>
                          <td className="cell-static">
                            {editable && <button className="btn btn-quiet" onClick={() => addReturn(r)} disabled={!r.values.flight_number}
                                                 aria-label={`Add return flight of ${r.values.flight_number || "new row"}`}>Add return</button>}
                            {editable && (r.status === "DRAFT" || !r.id) && <button className="btn btn-quiet" onClick={() => remove(r)} aria-label={`Delete ${r.values.flight_number || "new row"}`}>Delete</button>}
                            {can(me, "flight_log.return") && (r.status === "SUBMITTED" || r.status === "VERIFIED") && <button className="btn btn-quiet" onClick={() => setReturning(r)}>Send back</button>}
                          </td>
                        </tr>
                        {(used.length > 0 || r.values.not_used.length > 0 || detailSummary(r.values)) && (
                          <tr className="row-error"><td colSpan={cols} style={{ background: "#f7f8f7", color: "var(--ink-2)" }}>
                            {detailSummary(r.values) && <>{detailSummary(r.values)}. </>}
                            {used.length > 0 && <>Used: {used.map(([c, q]) => `${byCode.get(c)?.name ?? c} ${q}`).join("; ")}. </>}
                            {r.values.not_used.length > 0 && <strong style={{ color: "var(--warn)" }}>Not used: {r.values.not_used.map((c) => `${byCode.get(c)?.name ?? c} (${r.values.service_notes[c] ?? "no reason"})`).join("; ")}.</strong>}
                          </td></tr>
                        )}
                        {r.status === "RETURNED" && r.return_reason && (
                          <tr className="row-error"><td colSpan={cols} style={{ background: "var(--warn-bg)", color: "#4d3200" }}>
                            <strong>Returned:</strong> {r.return_reason} Correct the flight, then verify it again.</td></tr>
                        )}
                        {errs.length > 0 && (
                          <tr className="row-error"><td colSpan={cols} role="alert"><strong>{r.values.flight_number || "New row"}:</strong> {errs.join(" ")}</td></tr>
                        )}
                        {(() => {
                          // After the second leg of a round trip: both legs together.
                          const p = partner.get(r.key);
                          const first = p ? visible.find((x) => x.key === p) : undefined;
                          if (!first || visible.indexOf(first) > visible.indexOf(r)) return null;
                          const pair = [first, r];
                          const sum = (f: keyof Values) => pair.reduce((t, x) => t + num(String(x.values[f] ?? "")), 0);
                          const totals: Record<string, number> = {};
                          for (const x of pair) for (const [cur, v] of Object.entries(x.cost_totals ?? {})) totals[cur] = (totals[cur] ?? 0) + Number(v);
                          const unsaved = pair.some((x) => x.dirty || !x.id);
                          return (
                            <tr className="round-trip" data-testid="round-trip">
                              <td colSpan={cols}>
                                <strong>Round trip {first.values.flight_number}/{r.values.flight_number}</strong> ({first.values.route_from}–{first.values.route_to}–{r.values.route_to}):
                                {" "}POB {sum("pax_pob")}{paxSplit && <>, Nepali {sum("pax_nepali")}, Foreigner {sum("pax_foreign")}, Transit {sum("pax_transit")}, Infant {sum("pax_infant")}</>}{saarc && <>, outside SAARC {sum("pax_transit")}, infant {sum("pax_infant")}</>};
                                {" "}cargo {fmtQty(sum("cargo_in_kg") + sum("cargo_out_kg"))} kg (in {fmtQty(sum("cargo_in_kg"))}, out {fmtQty(sum("cargo_out_kg"))})
                                {showCost && <>; amount {unsaved ? "after saving" : Object.entries(totals).map(([cur, v]) => `${cur} ${money(String(v))}`).join(" + ") || "—"}</>}.
                                {" "}<button className="btn btn-quiet" onClick={() => openSheet(pair.map((x) => x.key))}>Open round trip services</button>
                              </td>
                            </tr>
                          );
                        })()}
                      </Fragment>
                    );
                  })}
                </tbody>
                {editable && (
                  <tfoot>
                    <tr className="table-foot">
                      <td colSpan={recordTimes ? 18 : 16} className="muted" style={{ textAlign: "right" }}>
                        {chosen.length ? `${chosen.length} flight(s) ticked` : "Tick flights on the left, then"}
                      </td>
                      <td colSpan={cols - (recordTimes ? 18 : 16)}>
                        <span style={{ display: "flex", gap: 8 }}>
                          <button className="btn btn-primary" onClick={openServices} disabled={!chosen.length || !contracted.length}>Add services</button>
                        </span>
                      </td>
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
            {visible.length === 0 && (
              <Empty title={rows.length ? "No flights with this status" : query ? `No flight ${query} in this period` : "No flights logged in this period"}
                     hint={editable && !rows.length ? "Add a flight, add a return flight, or import from Excel." : undefined}>
                {editable && !rows.length && <button className="btn btn-primary" onClick={() => addRow()}>Add flight</button>}
              </Empty>
            )}
            {editable && (
              <p className="kbd">Keyboard: <kbd>Tab</kbd> next field, <kbd>Enter</kbd> same field on the next row (adds a row at the end),{" "}
                <kbd>↑</kbd> <kbd>↓</kbd> move between rows, <kbd>Ctrl</kbd>+<kbd>S</kbd> save.</p>
            )}
          </>
        )}
      </div>

      {sheetRow && (
        <ServiceSheet key={sheetRow.key} row={sheetRow} stationId={stationId} stationCode={code} services={forAircraft(sheetRow.values)} adjustments={adjustments}
                      locked={locked(sheetRow)} showCost={showCost} canVerify={canVerify} onClose={() => setSheetKeys([])}
                      onChange={(fn, field) => patchRow(sheetRow.key, fn, field)}
                      onVerify={() => { const keys = sheetRows.map((r) => r.key); setSheetKeys([]); askVerify(keys); }}
                      verifyCount={sheetRows.length}
                      onAddToOthers={sheetRows.length > 1 ? (svcCode, qty, amount) => {
                        const cargo = byCode.get(svcCode)?.category.startsWith("Cargo");
                        const keys = new Set(sheetRows.filter((r) => r.key !== sheetRow.key && (cargo || !arrivalCargoOnly(r.values, code))).map((r) => r.key));
                        setRows((rs) => rs.map((r) => keys.has(r.key) ? {
                          ...r, dirty: true,
                          values: { ...r.values, services: { ...r.values.services, [svcCode]: qty }, not_used: r.values.not_used.filter((c) => c !== svcCode),
                                    amounts: amount ? { ...r.values.amounts, [svcCode]: amount } : (() => { const { [svcCode]: _a, ...rest } = r.values.amounts; return rest; })() },
                        } : r));
                      } : undefined}
                      header={segmentTabs}
                      footer={sheetRows.length > 1 ? <p className="muted">The {totalLabel.toLowerCase()} tab shows all segments worked out together.</p> : null} />
      )}
      {showTotal && (
        <CombinedSheet rows={sheetRows} title={totalLabel} header={segmentTabs} services={forAircraft(sheetRows[0].values)} stationId={stationId}
                       stationCode={code} showCost={showCost} onClose={() => setSheetKeys([])} locked={sheetRows.some(locked)}
                       onQty={(key, svc, q) => patchRow(key, (v) => {
                         // An emptied box takes the service off that segment; a quantity puts it back as used.
                         const { [svc]: _gone, ...rest } = v.services;
                         return { ...v, services: q === "" ? rest : { ...v.services, [svc]: q }, not_used: v.not_used.filter((c) => c !== svc) };
                       })} />
      )}
      {returnOpen && (
        <ReturnFlightDialog stationCode={code} today={today} day={defaultDay} aircraft={aircraft} onClose={() => setReturnOpen(false)}
                            onAdd={(values) => {
                              const made = addRows(values.map(withDefaults));
                              setSelected(new Set(made.map((r) => r.key)));
                              setReturnOpen(false);
                              toast(values.length === 2 ? "Both legs added and selected: add their services, then save." : "Flight added: add its services, then save.");
                            }} />
      )}
      {reasonFor && (
        <ReasonDialog title={`Change ${reasonFor.length} saved flight(s)`} label="Remarks: why are you changing them?" confirm="Save changes"
                      hint={`${reasonFor.map((r) => r.values.flight_number).join(", ")}. The reason is kept with the change in the audit history${reasonFor.some((r) => r.status === "VERIFIED") ? "; a verified flight goes back to not verified and must be verified again" : ""}.`}
                      onClose={() => setReasonFor(null)} onSubmit={(reason) => save.mutateAsync(reason)} />
      )}
      {verifyIds && (
        <VerifyDialog count={verifyIds.length} onClose={() => setVerifyIds(null)}
                      onSubmit={async (name) => { await verify.mutateAsync({ ids: verifyIds, name }); setVerifyIds(null); }} />
      )}
      {returning && (
        <ReasonDialog title={`Return ${returning.values.flight_number} to ${code}`} label="Reason shown to the station" confirm="Return flight"
                      hint={returning.status === "VERIFIED" ? "This flight is verified. Returning it means it has to be corrected and verified again." : undefined}
                      onClose={() => setReturning(null)}
                      onSubmit={async (reason) => { await api.post(`/flight-logs/${returning.id}/return`, { reason }); await qc.invalidateQueries({ queryKey: ["flight-logs", stationId] }); toast("Flight returned to the station."); }} />
      )}
      {(() => {
        const r = usedOf ? rows.find((x) => x.key === usedOf) : undefined;
        return r ? <ServicesUsedDialog row={r} stationId={stationId} byCode={byCode} showCost={showCost} onClose={() => setUsedOf(null)} /> : null;
      })()}
      {importOpen && st && (
        <ImportDialog station={st} day={defaultDay} onClose={() => setImportOpen(false)}
                      onDone={async (n) => { setImportOpen(false); await qc.invalidateQueries({ queryKey: ["flight-logs", stationId] }); toast(`${n} row(s) imported.`); }} />
      )}
    </>
  );
}


/** The services recorded on one flight, opened from the "N used" count: what was used, the quantity, the rate and
 *  the amount per invoice (for those who see costs), and what was marked not used with its reason. */
function ServicesUsedDialog({ row, stationId, byCode, showCost, onClose }: {
  row: Row; stationId: string; byCode: Map<string, StationService>; showCost: boolean; onClose: () => void;
}) {
  const v = row.values;
  const cost = useCostPreview(stationId, v, showCost);
  const used = Object.entries(v.services).filter(([c, q]) => q && Number(q) !== 0 && !v.not_used.includes(c));
  const leg = [v.route_from, v.route_to].filter(Boolean).join("–");
  const details = detailSummary(v);
  return (
    <Dialog title={`Services of ${v.flight_number || "new flight"}${leg ? `, ${leg}` : ""}`} onClose={onClose} wide>
      <p className="muted" style={{ marginTop: 0 }}>
        {[v.departure_date || v.arrival_date, v.aircraft_reg && `${v.aircraft_reg}${v.aircraft_type ? ` (${v.aircraft_type})` : ""}`,
          v.pax_pob && `${v.pax_pob} POB`, (v.cargo_in_kg || v.cargo_out_kg) && `cargo in ${v.cargo_in_kg || 0} kg, out ${v.cargo_out_kg || 0} kg`,
          details].filter(Boolean).join(" · ")}
      </p>
      {row.dirty && <div className="notice" role="status">This flight has changes that are not saved yet; the list shows them as entered.</div>}
      {showCost
        ? (cost.isLoading ? <Loading /> : cost.data?.cost ? <CostTable cost={cost.data.cost} />
          : cost.isError ? <ErrorState error={cost.error} onRetry={() => cost.refetch()} />
          : <div className="notice" role="status">{cost.data?.errors?.map((e) => e.message).join(" ") || "The amounts could not be worked out."}</div>)
        : used.length > 0 && (
          <table className="grid" aria-label="Services used">
            <thead><tr><th>Service</th><th>Unit</th><th>Invoice</th><th className="num">Quantity used</th></tr></thead>
            <tbody>{used.map(([c, q]) => (
              <tr key={c}><td style={{ whiteSpace: "normal" }}>{byCode.get(c)?.name ?? c}</td><td>{byCode.get(c)?.unit ?? ""}</td>
                <td>{byCode.get(c)?.vendor ?? ""}</td><td className="num">{q}</td></tr>))}</tbody>
          </table>)}
      {v.not_used.length > 0 && (
        <>
          <h3 style={{ marginBottom: 4 }}>Marked not used</h3>
          <table className="grid" aria-label="Services marked not used">
            <thead><tr><th>Service</th><th>Reason</th></tr></thead>
            <tbody>{v.not_used.map((c) => (
              <tr key={c}><td style={{ whiteSpace: "normal" }}>{byCode.get(c)?.name ?? c}</td><td style={{ whiteSpace: "normal" }}>{v.service_notes[c] || "no reason given"}</td></tr>))}</tbody>
          </table>
        </>
      )}
      {v.remarks && <p><strong>Remarks:</strong> {v.remarks}</p>}
      <div className="actions"><button className="btn" onClick={onClose}>Close</button></div>
    </Dialog>
  );
}

/** Flight details shown under the row, e.g. "Charter, one-leg load, ATB without load change (50%), MTOW 77,000 kg". */
function detailSummary(v: Values): string {
  const parts = [
    v.flight_type !== "SCHEDULE" ? TYPE_LABEL[v.flight_type] : "",
    v.one_leg_load ? "one-leg load" : "",
    v.atb ? ATB_LABEL[v.atb] : "",
    v.mtow_kg ? `MTOW ${Number(v.mtow_kg).toLocaleString("en-US")} kg` : "",
  ].filter(Boolean);
  return parts.join(", ");
}

/** Services grouped as the contract team ordered them: main charge first, then cargo, then the most used. */
function ServiceOptions({ services }: { services: StationService[] }) {
  const groups = [...new Set(services.map((s) => s.category))];
  return (
    <>
      {groups.map((g) => (
        <optgroup key={g} label={g}>
          {services.filter((s) => s.category === g).map((s) => (
            <option key={s.code} value={s.code}>
              {s.name} ({s.unit}){s.on_quotation ? ", on quotation" : s.basis === "UNIT" && s.rate ? `, ${s.currency} ${s.rate}` : ""}
            </option>
          ))}
        </optgroup>
      ))}
    </>
  );
}

function useCostPreview(stationId: string, v: Values, enabled: boolean) {
  const body = JSON.stringify(v);
  const [debounced, setDebounced] = useState(body);
  useEffect(() => { const t = setTimeout(() => setDebounced(body), 400); return () => clearTimeout(t); }, [body]);
  return useQuery({
    queryKey: ["preview-cost", stationId, debounced], enabled, staleTime: 30_000,
    queryFn: () => api.post<{ errors: { field: string; message: string }[]; cost: FlightCost | null }>("/flight-logs/preview-cost", {
      station_id: stationId, row: JSON.parse(debounced) }),
  });
}

/** The services used on one flight, picked from the station's contract list, with the flight details that change the charge. */
function ServiceSheet({ row, stationId, stationCode, services, adjustments, locked, onClose, onChange, showCost, canVerify, onVerify,
  header, footer, onAddToOthers, verifyCount = 1 }: {
  row: Row; stationId: string; stationCode: string; services: StationService[]; adjustments: RateAdjustmentInfo[];
  locked: boolean; onClose: () => void; showCost: boolean; canVerify: boolean; onVerify: () => void;
  onChange: (fn: (v: Values) => Values, field?: string) => void;
  header?: React.ReactNode; footer?: React.ReactNode; verifyCount?: number;
  onAddToOthers?: (code: string, qty: string, amount: string) => void;
}) {
  const [toAll, setToAll] = useState(false);
  const v = row.values;
  const recorded = (code: string) => code in v.services || v.not_used.includes(code);
  // Services listed in the sheet: those recorded, plus any just picked from the list (quantity still empty).
  const [picked, setPicked] = useState<string[]>([]);
  // The usual services are listed on every flight (quantity 0) unless removed here.
  const [hidden, setHidden] = useState<string[]>([]);
  const { two, kind, inKind, setKind } = useKind(services);
  // An arrival at a station invoiced on the departure lists cargo only; anything else already recorded on it stays visible.
  const cargoOnly = arrivalCargoOnly(v, stationCode);
  const inUse = (code: string) => num(v.services[code] ?? "") > 0 || v.not_used.includes(code) || code in v.amounts;
  const here = (s: StationService) => !cargoOnly || s.category.startsWith("Cargo") || inUse(s.code);
  const listed = services.filter((s) => inKind(s) && here(s) && (recorded(s.code) || picked.includes(s.code) || (s.preselected && !hidden.includes(s.code))));
  const unknown = [...Object.keys(v.services), ...v.not_used].filter((c, i, all) => all.indexOf(c) === i && !services.some((s) => s.code === c));
  const available = services.filter((s) => inKind(s) && (!cargoOnly || s.category.startsWith("Cargo")) && !listed.some((l) => l.code === s.code));
  const misplaced = cargoOnly && listed.some((s) => !s.category.startsWith("Cargo") && num(v.services[s.code] ?? "") > 0);
  const usedIn = (k: Kind) => services.filter((s) => s.invoice_kind === k && num(v.services[s.code] ?? "") > 0 && !v.not_used.includes(s.code)).length;
  const shownContracts = new Set(services.filter(inKind).map((s) => s.contract));
  const [choice, setChoice] = useState("");
  const [qty, setQty] = useState("");
  const [amount, setAmount] = useState("");
  const [amountTyped, setAmountTyped] = useState(false);
  const qtyRef = useRef<HTMLInputElement>(null);
  const preview = useCostPreview(stationId, forPreview(v, stationCode), showCost && listed.length + unknown.length > 0);
  const whole = preview.data?.cost ?? null;
  // Only the chosen invoice's charges are shown and totalled.
  const cost = whole && two ? { ...whole, by_contract: whole.by_contract.filter((g) => shownContracts.has(g.contract)) } : whole;
  const lineAmount = (code: string) => cost?.by_contract.flatMap((g) => g.lines).find((l) => l.service_code === code);
  const mv = movementAt(v, stationCode);

  const chosenSvc = services.find((s) => s.code === choice);
  // The turnaround handling charge and the conditions that adjust it, ticked from this flight's details.
  const main = services.find((s) => s.adjustable && s.basis === "UNIT" && s.rate && adjustments.some((a) => a.contract_id === s.contract_id));
  const mainAdjustments = main ? adjustments.filter((a) => a.contract_id === main.contract_id) : [];
  const mainParts = main ? handlingParts(Number(main.rate), mainAdjustments, v) : null;
  const toggleAdjustment = (a: RateAdjustmentInfo, on: boolean) => {
    if (a.condition === "CHARTER") setField("flight_type", on ? "CHARTER" : "SCHEDULE");
    else if (a.condition === "VIP") setField("flight_type", on ? "VIP" : "SCHEDULE");
    else if (a.condition === "ONE_LEG") setField("one_leg_load", on);
    else if (a.condition === "PROMO") setField("promo_period", on);
    else if (a.condition === "ATB_NO_LOAD") setField("atb", on ? "NO_LOAD" : "");
    else if (a.condition === "ATB_LOAD") setField("atb", on ? "LOAD" : "");
  };
  // The amount box follows the rate until the station types its own amount.
  useEffect(() => {
    if (amountTyped) return;
    const e = estimate(chosenSvc, qty.trim() || "1", v, adjustments);
    setAmount(e === null ? "" : e.toFixed(2));
  }, [choice, qty, v.flight_type, v.one_leg_load, v.atb, v.cargo_in_kg, v.cargo_out_kg, amountTyped]);

  const setQuantity = (code: string, value: string) => onChange((x) => ({ ...x, services: { ...x.services, [code]: value } }), `services.${code}`);
  const setTyped = (code: string, value: string) => onChange((x) => {
    const amounts = { ...x.amounts };
    if (value.trim()) amounts[code] = value; else delete amounts[code];
    return { ...x, amounts };
  }, `services.${code}`);
  const setUnused = (code: string, on: boolean) => onChange((x) => ({
    ...x, not_used: on ? [...x.not_used.filter((c) => c !== code), code] : x.not_used.filter((c) => c !== code),
  }), `services.${code}`);
  const setField = <K extends keyof Values>(field: K, value: Values[K]) => onChange((x) => ({ ...x, [field]: value }), field as string);
  const setNote = (code: string, value: string) => onChange((x) => ({ ...x, service_notes: { ...x.service_notes, [code]: value } }), `services.${code}`);
  const remove = (code: string) => {
    setPicked((p) => p.filter((c) => c !== code));
    setHidden((h) => [...h, code]);
    onChange((x) => {
      const { [code]: _q, ...rest } = x.services;
      const { [code]: _n, ...notes } = x.service_notes;
      const { [code]: _a, ...amounts } = x.amounts;
      return { ...x, services: rest, service_notes: notes, amounts, not_used: x.not_used.filter((c) => c !== code) };
    }, `services.${code}`);
  };
  const add = () => {
    if (!choice) return;
    setPicked((p) => [...p, choice]);
    setHidden((h) => h.filter((c) => c !== choice));
    const q = qty.trim() || "1";
    const worked = estimate(chosenSvc, q, v, adjustments);
    onChange((x) => {
      const amounts = { ...x.amounts };
      // keep a typed amount only when it differs from what the rate gives
      if (amountTyped && amount.trim() && (worked === null || Number(amount) !== worked)) amounts[choice] = amount.trim();
      else delete amounts[choice];
      return { ...x, services: { ...x.services, [choice]: q }, amounts };
    }, `services.${choice}`);
    if (toAll && onAddToOthers) onAddToOthers(choice, q, amountTyped ? amount.trim() : "");
    setChoice(""); setQty(""); setAmount(""); setAmountTyped(false);
  };

  return (
    <Dialog title={`Services for ${v.flight_number || "new flight"}${mv ? ` ${mv === "ARR" ? "arrival" : "departure"}` : ""}${v.route_from && v.route_to ? `, ${v.route_from}–${v.route_to}` : ""}`} onClose={onClose} wide>
      {header}
      {locked && <p className="muted">You can view this flight; station staff change it.</p>}
      {cargoOnly && (
        <p className="muted" data-testid="arrival-note">
          Arrival in {stationCode}: only the cargo that came in is recorded here. Every other service goes on the departure flight.
          {misplaced && <strong> This arrival has other services on it: remove them here and enter them on the departure flight.</strong>}
        </p>
      )}
      <fieldset className="note-details" aria-label="Flight details">
        <legend>Flight details</legend>
        {two && <KindPicker id="cn-kind" kind={kind} onChange={setKind} counts={{ AIRPORT: usedIn("AIRPORT"), GROUND_HANDLING: usedIn("GROUND_HANDLING") }} code={stationCode} />}
        <div className="filter"><label htmlFor="cn-type">Type of flt</label>
          <select id="cn-type" value={v.flight_type} disabled={locked} onChange={(e) => setField("flight_type", e.target.value as FlightType)}>
            <option value="SCHEDULE">Schedule</option><option value="CHARTER">Charter</option><option value="VIP">VIP</option></select></div>
        {!mainAdjustments.length && !NO_ATB_STATIONS.includes(stationCode) && <>
          <div className="filter"><label htmlFor="cn-atb">Air turn back</label>
            <select id="cn-atb" value={v.atb} disabled={locked} onChange={(e) => setField("atb", e.target.value as Atb)}>
              {(Object.keys(ATB_LABEL) as Atb[]).map((k) => <option key={k} value={k}>{ATB_LABEL[k]}</option>)}</select></div>
          <div className="filter"><label htmlFor="cn-oneleg" style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <input id="cn-oneleg" type="checkbox" checked={v.one_leg_load} disabled={locked} style={{ minHeight: 0 }}
                   onChange={(e) => setField("one_leg_load", e.target.checked)} />One-leg load (completely empty one way)</label></div>
        </>}
        {(["flight_type", "mtow_kg", "atb", "one_leg_load"] as const).filter((f) => row.errors[f]).map((f) => (
          <p key={f} className="field-error" role="alert">{row.errors[f]}</p>))}
      </fieldset>
      {/* Dhaka: SAARC, outside SAARC and infants are entered in the flight log grid itself. */}
      {main && mainAdjustments.length > 0 && (!cargoOnly || misplaced) && (
        <fieldset className="note-details adjustments" aria-label="Turnaround handling adjustments">
          <legend>{main.name}: {main.currency} {money(main.rate)} base, adjusted</legend>
          <table className="grid" style={{ width: "100%" }}>
            <thead><tr><th>Applies</th><th>Condition</th><th className="num">%</th><th className="num">{main.currency}</th><th className="num">Net charge</th></tr></thead>
            <tbody>
              {mainAdjustments.map((a) => {
                const base = Number(main.rate), pct = Number(a.percent);
                const on = adjustmentApplies(a, v);
                const alone = a.condition.startsWith("ATB") ? base * pct / 100 : base * pct / 100;
                const fixed = a.condition === "ALWAYS";
                return (
                  <tr key={a.id} className={on ? "" : "muted"}>
                    <td><input type="checkbox" checked={on} disabled={locked || fixed || !a.active} style={{ minHeight: 0 }}
                               aria-label={a.label} onChange={(e) => toggleAdjustment(a, e.target.checked)} /></td>
                    <td style={{ whiteSpace: "normal" }}>{a.label}{fixed ? " (all flights)" : ""}{!a.active ? " (not in use here)" : ""}</td>
                    <td className="num">{pct > 0 ? "+" : ""}{a.percent}%</td>
                    <td className="num">{a.condition.startsWith("ATB") ? money(String(alone)) : pct < 0 ? `(${money(String(-alone))})` : `+${money(String(alone))}`}</td>
                    <td className="num">{money(String(a.condition.startsWith("ATB") ? alone : base + alone))}</td>
                  </tr>
                );
              })}
              <tr className="total"><td colSpan={4}>This flight, per turn{v.atb ? " including the air turn back" : ""}</td>
                <td className="num" data-testid="handling-net"><strong>{main.currency} {money(String(mainParts!.net + mainParts!.atb))}</strong></td></tr>
            </tbody>
          </table>
        </fieldset>
      )}

      {!locked && (
        <form className="add-service" onSubmit={(e) => { e.preventDefault(); add(); }} aria-label="Add a service used">
          <div className="filter grow"><label htmlFor="svc-pick">Service used</label>
            <select id="svc-pick" value={choice} autoFocus
                    onChange={(e) => { setChoice(e.target.value); setAmountTyped(false); if (e.target.value) setTimeout(() => qtyRef.current?.focus(), 0); }}>
              <option value="">{available.length ? `Choose from ${available.length} service(s) in ${two ? `the ${kind === "AIRPORT" ? "airport" : "ground handling"} contract` : "this station's contracts"}` : "Every contract service is already listed"}</option>
              <ServiceOptions services={available} />
            </select></div>
          <div className="filter"><label htmlFor="svc-qty">Quantity{chosenSvc ? `, ${chosenSvc.unit}` : ""}</label>
            <input id="svc-qty" ref={qtyRef} inputMode="decimal" style={{ width: 100 }} value={qty} placeholder="1" onChange={(e) => setQty(e.target.value)} /></div>
          <div className="filter"><label htmlFor="svc-amount">Amount{chosenSvc ? ` (${chosenSvc.currency})` : ""}</label>
            <input id="svc-amount" inputMode="decimal" style={{ width: 110 }} value={amount} className="n"
                   placeholder={chosenSvc?.on_quotation ? "quotation" : ""}
                   onChange={(e) => { setAmount(e.target.value); setAmountTyped(true); }} /></div>
          <button type="submit" className="btn btn-primary" disabled={!choice}>Add service</button>
          {onAddToOthers && (
            <label style={{ display: "flex", gap: 6, alignItems: "center", alignSelf: "center" }}>
              <input type="checkbox" checked={toAll} onChange={(e) => setToAll(e.target.checked)} style={{ minHeight: 0 }} />
              Add to every segment</label>
          )}
          {canVerify && row.status !== "VERIFIED" && (
            <button type="button" className="btn" onClick={onVerify} title="Save first, then type the name of the person who verified">{verifyCount > 1 ? `Verify all ${verifyCount} by…` : "Verify by…"}</button>
          )}
        </form>
      )}
      {chosenSvc?.adjustable && (
        <p className="muted" style={{ marginTop: -4 }}>
          {chosenSvc.currency} {chosenSvc.rate} base, with: {adjustments.filter((a) => a.contract_id === chosenSvc.contract_id && a.active)
            .map((a) => `${a.label} ${Number(a.percent) > 0 ? "+" : ""}${a.percent}%`).join("; ")}. The ones that apply to this flight are worked out from the flight details above.
        </p>
      )}

      {listed.length === 0 && unknown.length === 0
        ? <Empty title="No services recorded on this flight" hint={locked ? undefined : "Choose each service used from the list above and enter its quantity."} />
        : (
        <div className="table-wrap" style={{ maxHeight: "46vh" }}>
          <table className="grid entry" aria-label="Services recorded on this flight">
            <thead><tr><th>Service</th><th>Unit</th>{showCost && <th className="num">Rate</th>}<th className="num">Quantity used</th>{showCost && <th className="num">Amount</th>}<th>Not used</th><th>Reason, if not used</th><th><span className="sr-only">Remove</span></th></tr></thead>
            <tbody>
              {listed.map((s) => {
                const unused = v.not_used.includes(s.code);
                // Why a line cannot be charged on this flight is shown at once, not only after saving.
                const err = row.errors[`services.${s.code}`] ?? (unused || !Number(v.services[s.code] || 0) ? undefined
                  : preview.data?.errors.find((e) => e.field === `services.${s.code}`)?.message);
                const line = lineAmount(s.code);
                return (
                  <Fragment key={s.code}>
                    <tr>
                      <td className="cell-static" style={{ whiteSpace: "normal" }}>{s.name}
                        {s.on_quotation && <span className="muted"> (charged on quotation)</span>}</td>
                      <td className="cell-static">{s.unit}</td>
                      {showCost && <td className="num cell-static">{s.on_quotation ? "quotation" : s.basis === "UNIT" && s.rate ? money(s.rate) : s.percent ? `${s.percent}%` : ""}</td>}
                      <td><input className="n" inputMode="decimal" style={{ width: 100 }} value={unused ? "" : v.services[s.code] ?? ""} readOnly={locked || unused}
                                 aria-label={`${s.name}, quantity used`} aria-invalid={err ? true : undefined} placeholder={unused ? "not used" : "0"}
                                 onChange={(e) => setQuantity(s.code, e.target.value)} /></td>
                      {showCost && (
                        <td><input className="n" inputMode="decimal" style={{ width: 110 }} readOnly={locked || unused}
                                   value={unused ? "" : v.amounts[s.code] ?? ""} aria-label={`${s.name}, amount`}
                                   placeholder={unused ? "" : line ? money(line.worked_out ?? line.amount) : !Number(v.services[s.code] || 0) ? "-" : preview.isFetching ? "…" : ""}
                                   title="Worked out from the contract rate. Type an amount only to replace it."
                                   onChange={(e) => setTyped(s.code, e.target.value)} />
                          {line?.draft && <div className="utc">draft rate</div>}
                          {line?.carried_from && <div className="utc" title="No newer rate is entered yet. When it is, this flight is re-priced by itself.">
                            last rate (ended {line.carried_from})</div>}</td>
                      )}
                      <td className="cell-static"><input type="checkbox" checked={unused} disabled={locked} style={{ minHeight: 0 }}
                                                         aria-label={`${s.name}, not used`} onChange={(e) => setUnused(s.code, e.target.checked)} /></td>
                      <td>{unused && <input style={{ width: 220 }} maxLength={200} value={v.service_notes[s.code] ?? ""} readOnly={locked}
                                           aria-label={`${s.name}, reason not used`} placeholder="Required" onChange={(e) => setNote(s.code, e.target.value)} />}</td>
                      <td className="cell-static">{!locked && <button type="button" className="btn btn-quiet" onClick={() => remove(s.code)} aria-label={`Remove ${s.name}`}>Remove</button>}</td>
                    </tr>
                    {err && <tr className="row-error"><td colSpan={8} role="alert">{err}</td></tr>}
                  </Fragment>
                );
              })}
              {unknown.map((c) => (
                <tr key={c}><td className="cell-static" colSpan={showCost ? 6 : 4}>{c} <span className="muted">(no longer in this station's contracts)</span></td>
                  <td colSpan={2}>{!locked && <button type="button" className="btn btn-quiet" onClick={() => remove(c)}>Remove</button>}</td></tr>
              ))}
              {showCost && cost && (
                <tr className="total"><td colSpan={4}><strong>Total amount</strong> <span className="muted">(before tax; tax is added in the summary below)</span></td>
                  <td className="num" data-testid="sheet-total"><strong>{cost.by_contract.map((g) => `${g.currency} ${money(g.subtotal)}`).join(" + ") || "—"}</strong></td><td colSpan={3} /></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {showCost && cost && (cost.by_contract.length > 0 || cost.problems.length > 0) && (
        <details className="sheet-cost">
          <summary>How the amount is worked out{cost.uses_draft_rates ? " (includes draft rates not yet approved)" : ""}
            {cost.uses_carried_rates ? " (uses the last rate until the new rate is entered)" : ""}</summary>
          <CostTable cost={cost} />
        </details>
      )}
      {showCost && <InvoiceSummary stationId={stationId} stationCode={stationCode} rows={[row]} kind={two ? kind : undefined}
                                   title={footer ? `This segment: ${row.values.flight_number || "new flight"}` : "Summary"} />}
      {footer}
      <div className="actions"><button className="btn btn-primary" onClick={onClose}>Done</button></div>
      <p className="muted" style={{ marginTop: 6 }}>Changes are kept in the grid and stored when you press Save. Services left at quantity 0 are not charged.</p>
    </Dialog>
  );
}

/** Several flights (a round trip) worked out together: each service's quantity on every segment and in total,
 * then the charges of all of them in the invoice layout. Changes are made on the segment tabs. */
function CombinedSheet({ rows, title, header, services, stationId, stationCode, showCost, onClose, locked, onQty }: {
  rows: Row[]; title: string; header: React.ReactNode; services: StationService[]; stationId: string; stationCode: string;
  showCost: boolean; onClose: () => void; locked: boolean; onQty: (key: string, svc: string, qty: string) => void;
}) {
  const qty = (r: Row, code: string) => (r.values.not_used.includes(code) ? 0 : num(r.values.services[code] ?? ""));
  const { two, kind, inKind, setKind } = useKind(services);
  const usedIn = (k: Kind) => services.filter((s) => s.invoice_kind === k && rows.some((r) => qty(r, s.code) > 0)).length;
  const paxSplit = PAX_SPLIT_STATIONS.includes(stationCode);
  const saarc = SAARC_STATIONS.includes(stationCode);
  // Quantities are typed here for every segment: the services any segment lists (the usual ones start at 0).
  const [picked, setPicked] = useState<string[]>([]);
  const listed = (s: StationService) => picked.includes(s.code) || rows.some((r) => s.code in r.values.services && !r.values.not_used.includes(s.code));
  const codes = services.filter((s) => inKind(s) && listed(s));
  const available = services.filter((s) => inKind(s) && !listed(s));
  const [choice, setChoice] = useState("");
  const [addQty, setAddQty] = useState("");
  const [forSeg, setForSeg] = useState("all");
  const [addNote, setAddNote] = useState("");
  const chosenSvc = services.find((x) => x.code === choice);
  // An arrival at a station that bills on the departure takes only cargo.
  const open = (r: Row, s: StationService) => !locked && (s.category.startsWith("Cargo") || !arrivalCargoOnly(r.values, stationCode));
  const sum = (f: keyof Values) => rows.reduce((t, r) => t + num(String(r.values[f] ?? "")), 0);
  const first = rows[0].values, last = rows[rows.length - 1].values;
  return (
    <Dialog title={`${title}: ${rows.map((r) => r.values.flight_number || "new").join(" / ")}${first.route_from ? `, ${first.route_from}–${first.route_to}${last.route_to && last.route_to !== first.route_to ? `–${last.route_to}` : ""}` : ""}`} onClose={onClose} wide>
      {header}
      <p data-testid="combined-facts">
        POB {sum("pax_pob")}{paxSplit && <> (Nepali {sum("pax_nepali")}, foreigner {sum("pax_foreign")}, transit {sum("pax_transit")}, infant {sum("pax_infant")})</>}{saarc && <> (outside SAARC {sum("pax_transit")}, infant {sum("pax_infant")})</>}.
        {" "}Cargo <strong>{fmtQty(sum("cargo_in_kg") + sum("cargo_out_kg"))} kg</strong> (in {fmtQty(sum("cargo_in_kg"))}, out {fmtQty(sum("cargo_out_kg"))}).
      </p>
      {two && <div className="note-details" style={{ marginBottom: 8 }}>
        <KindPicker id="ct-kind" kind={kind} onChange={setKind} counts={{ AIRPORT: usedIn("AIRPORT"), GROUND_HANDLING: usedIn("GROUND_HANDLING") }} code={stationCode} /></div>}
      {!locked && (
        <form className="add-service" aria-label="Add a service with its quantity" onSubmit={(e) => {
          e.preventDefault();
          const svc = services.find((x) => x.code === choice);
          if (!svc) return;
          const targets = rows.filter((r, i) => (forSeg === "all" || String(i) === forSeg) && open(r, svc));
          if (!targets.length) { setAddNote(`${svc.name} is billed on the departing flight: add it to the departure.`); return; }
          for (const r of targets) onQty(r.key, svc.code, addQty.trim() || "1");
          if (!picked.includes(svc.code)) setPicked((p) => [...p, svc.code]);
          setAddNote(""); setChoice(""); setAddQty("");
        }}>
          <div className="filter grow"><label htmlFor="ct-pick">Service used</label>
            <select id="ct-pick" value={choice} onChange={(e) => { setChoice(e.target.value); setAddNote(""); }}>
              <option value="">{available.length ? `Choose from ${available.length} service(s)` : "Every contract service is already listed"}</option>
              <ServiceOptions services={available} />
            </select></div>
          <div className="filter"><label htmlFor="ct-qty">Quantity{chosenSvc ? `, ${chosenSvc.unit}` : ""}</label>
            <input id="ct-qty" inputMode="decimal" style={{ width: 100 }} value={addQty} placeholder="1" maxLength={12}
                   onChange={(e) => setAddQty(e.target.value.replace(/[^0-9.]/g, ""))} /></div>
          <div className="filter"><label htmlFor="ct-for">For</label>
            <select id="ct-for" value={forSeg} onChange={(e) => setForSeg(e.target.value)}>
              <option value="all">Every segment</option>
              {rows.map((r, i) => <option key={r.key} value={String(i)}>Segment {i + 1}: {r.values.flight_number || "new"}</option>)}
            </select></div>
          <button className="btn btn-primary" type="submit" disabled={!choice}>Add service</button>
        </form>)}
      {addNote && <p className="tc-bad" role="status" style={{ marginTop: 0 }}>{addNote}</p>}
      {codes.length === 0 ? <Empty title="No services listed yet" hint="Choose a service above, then type each segment's quantity." /> : (
        <div className="table-wrap" style={{ maxHeight: "40vh" }}>
          <table className="grid" aria-label="Services on all segments">
            <thead><tr><th>Service</th><th>Unit</th>{showCost && <th className="num">Rate</th>}
              {rows.map((r, i) => <th key={r.key} className="num">Segment {i + 1}<br /><span style={{ fontWeight: 400 }}>{r.values.flight_number}</span></th>)}
              <th className="num">Total quantity</th></tr></thead>
            <tbody>
              {codes.map((s) => (
                <tr key={s.code}>
                  <td style={{ whiteSpace: "normal" }}>{s.name}</td><td>{s.unit}</td>
                  {showCost && <td className="num">{s.basis === "UNIT" && s.rate ? money(s.rate) : ""}</td>}
                  {rows.map((r, i) => (
                    <td key={r.key} className="num">
                      {open(r, s)
                        ? <input className="qty-input" inputMode="decimal" style={{ width: 80, textAlign: "right" }} maxLength={12}
                                 aria-label={`${s.name}, segment ${i + 1} ${r.values.flight_number}`}
                                 value={r.values.services[s.code] ?? ""}
                                 onChange={(e) => onQty(r.key, s.code, e.target.value.replace(/[^0-9.]/g, ""))} />
                        : fmtQty(qty(r, s.code)) === "0" ? "-" : fmtQty(qty(r, s.code))}
                    </td>))}
                  <td className="num" data-testid={`total-${s.code}`}><strong>{fmtQty(rows.reduce((t, r) => t + qty(r, s.code), 0))}</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!locked && codes.length > 0 && <p className="muted" style={{ fontSize: 13 }}>Type each segment's quantity above. To add a service not listed, or an amount, open that segment's tab.</p>}
      {showCost && <InvoiceSummary stationId={stationId} stationCode={stationCode} rows={rows} title={title} kind={two ? kind : undefined} />}
      <div className="actions"><button className="btn btn-primary" onClick={onClose}>Done</button></div>
    </Dialog>
  );
}

type InvoiceLine = { label: string; qty: string; unit: string; rate: string | null; amount: string };
type InvoiceDoc = {
  contract: string; vendor: string; currency: string; sections: { title: string; lines: InvoiceLine[] }[];
  subtotal_a: string; less: InvoiceLine[]; subtotal_b: string; taxable: string; tax_name: string; tax_pct: string | null;
  tax: string; total: string; total_words: string; title?: string; invoice_kind?: string;
};
type InvoiceData = { station: string; flights: number; period: string; uses_draft_rates: boolean; uses_carried_rates?: boolean; problems: string[]; invoices: InvoiceDoc[] };

const amt = (v: string) => { const n = Number(v); return n === 0 ? "-" : n < 0 ? `(${money(String(-n))})` : money(v); };

/** The flight's charges laid out like the handling agent's invoice: every category, LESS the discounts, then tax and total. */
function InvoiceSummary({ stationId, stationCode, rows, title = "Summary", kind }: { stationId: string; stationCode: string; rows: Row[]; title?: string; kind?: Kind }) {
  const toast = useToast();
  const row = rows[0];
  const body = JSON.stringify(rows.map((r) => forPreview(r.values, stationCode)));
  const [debounced, setDebounced] = useState(body);
  useEffect(() => { const t = setTimeout(() => setDebounced(body), 500); return () => clearTimeout(t); }, [body]);
  const q = useQuery({
    queryKey: ["invoice-summary", stationId, debounced], staleTime: 30_000,
    queryFn: () => api.post<{ invoice: InvoiceData | null }>("/flight-logs/invoice", { station_id: stationId, rows: JSON.parse(debounced) }),
  });
  const data = q.data?.invoice;
  const canDownload = rows.every((r) => !!r.id && !r.dirty);
  return (
    <section className="invoice-summary" aria-label="Summary of charges">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <h3 style={{ margin: "10px 0 4px" }}>{title}{data ? `: ${data.station}, ${data.period}` : ""}</h3>
        <button className="btn" disabled={!canDownload} title={canDownload ? "" : "Save the flight first"}
                onClick={() => saveBlob("/flight-logs/invoice.pdf" + qs({ station_id: stationId, ids: rows.map((r) => r.id).join(",") }),
                                        `charges-${data?.station ?? ""}-${row.values.flight_number}.pdf`).catch((e) => toast(e.message, "bad"))}>
          Download invoice (PDF)
        </button>
      </div>
      {!data ? <p className="muted">{q.isFetching ? "Working out the charges…" : "Enter the flight's route and date to see the charges."}</p>
        : data.invoices.filter((inv) => !kind || !inv.invoice_kind || inv.invoice_kind === kind).map((inv) => (
          <Fragment key={inv.contract}>
          {inv.title && <h4 style={{ margin: "12px 0 4px" }}>{inv.title}</h4>}
          <table className="grid invoice" aria-label={`Charges, ${inv.vendor}`}>
            <thead><tr><th>Particulars</th><th className="num">Qty</th><th>Unit</th><th className="num">Rate ({inv.currency})</th><th className="num">Amount in {inv.currency}</th></tr></thead>
            <tbody>
              {inv.sections.map((sec) => (
                <Fragment key={sec.title}>
                  <tr className="invoice-head"><td colSpan={5}>{sec.title}</td></tr>
                  {sec.lines.map((l) => (
                    <tr key={l.label + l.rate}><td style={{ whiteSpace: "normal" }}>{l.label}</td><td className="num">{Number(l.qty).toLocaleString("en-US")}</td>
                      <td>{l.unit}</td><td className="num">{l.rate === null ? "" : money(l.rate)}</td><td className="num">{amt(l.amount)}</td></tr>
                  ))}
                </Fragment>
              ))}
              <tr className="total"><td colSpan={4} className="num">Sub total A</td><td className="num">{amt(inv.subtotal_a)}</td></tr>
              {inv.less.length > 0 && <>
                <tr className="invoice-head"><td colSpan={5}>Less</td></tr>
                {inv.less.map((l) => (
                  <tr key={l.label}><td style={{ whiteSpace: "normal" }}>{l.label}</td><td className="num">{l.qty}</td><td>{l.unit}</td>
                    <td className="num">{money(l.rate!)}</td><td className="num">{amt(l.amount)}</td></tr>
                ))}
                <tr className="total"><td colSpan={4} className="num">Sub total B</td><td className="num">{amt(inv.subtotal_b)}</td></tr>
              </>}
              <tr className="total"><td colSpan={4} className="num">Taxable amount</td><td className="num">{money(inv.taxable)}</td></tr>
              <tr><td colSpan={4} className="num">Add {inv.tax_pct ?? 0}% {inv.tax_name}</td><td className="num">{money(inv.tax)}</td></tr>
              <tr className="total"><td colSpan={4} className="num"><strong>Total amount</strong></td>
                <td className="num" data-testid="invoice-total"><strong>{inv.currency} {money(inv.total)}</strong></td></tr>
              <tr><td colSpan={5} className="muted">Amount in words: {inv.total_words}</td></tr>
            </tbody>
          </table>
          </Fragment>
        ))}
      {data?.uses_draft_rates && <p className="muted">Includes rates the contract team has not approved yet.</p>}
      {data?.uses_carried_rates && <p className="muted">Some rates have ended and no new rate is entered yet: the last rate is used until it is. Entering the new rate re-prices these flights.</p>}
    </section>
  );
}

/** Outbound and return legs entered together (or a single leg). */
function ReturnFlightDialog({ stationCode, today, day, aircraft, onClose, onAdd }: {
  stationCode: string; today: string; day: string; aircraft: Aircraft[]; onClose: () => void; onAdd: (values: Values[]) => void;
}) {
  const [legs, setLegs] = useState<1 | 2>(2);
  const [other, setOther] = useState("");
  const [reg, setReg] = useState("");
  const [type, setType] = useState<FlightType>("SCHEDULE");
  const [out, setOut] = useState({ flight: "", dep: day, arr: day });
  const [back, setBack] = useState({ flight: "", dep: day, arr: day });
  const [backTouched, setBackTouched] = useState(false);
  // The return leg fills itself in from the outbound one until it is changed by hand.
  useEffect(() => {
    if (!backTouched) setBack({ flight: returnFlightNo(out.flight), dep: out.arr, arr: out.arr });
  }, [out.flight, out.arr, backTouched]);
  const [error, setError] = useState("");
  const typeOf = aircraft.find((a) => a.registration === reg)?.aircraft_type ?? "";
  const leg = (flight: string, from: string, to: string, dep: string, arr: string): Values => ({
    ...blankValues(dep), flight_number: flight.trim().toUpperCase(), route_from: from, route_to: to,
    departure_date: dep, arrival_date: arr, aircraft_reg: reg, aircraft_type: typeOf, flight_type: type,
  });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const o = other.trim().toUpperCase();
    if (!/^[A-Z]{3,4}$/.test(o) || o === stationCode) { setError(`Enter the other airport's code, for example DOH (not ${stationCode}).`); return; }
    if (!out.flight.trim() || (legs === 2 && !back.flight.trim())) { setError("Enter the flight number of each leg."); return; }
    if (out.arr < out.dep || (legs === 2 && (back.arr < back.dep || back.dep < out.dep))) { setError("Check the dates: arrival cannot be before departure, and the return leg comes after the outbound one."); return; }
    const values = [leg(out.flight, stationCode, o, out.dep, out.arr)];
    if (legs === 2) values.push(leg(back.flight, o, stationCode, back.dep, back.arr));
    onAdd(values);
  };
  const legFields = (label: string, v: typeof out, set: (x: typeof out) => void, from: string, to: string, id: string) => (
    <fieldset className="note-details">
      <legend>{label}: {from || "…"} to {to || "…"}</legend>
      <div className="filter"><label htmlFor={`${id}-flt`}>Flight</label>
        <input id={`${id}-flt`} maxLength={8} style={{ width: 90 }} value={v.flight} onChange={(e) => set({ ...v, flight: e.target.value.toUpperCase() })} /></div>
      <div className="filter"><label htmlFor={`${id}-dep`}>Departure date</label>
        <input id={`${id}-dep`} type="date" max={today} value={v.dep} onChange={(e) => set({ ...v, dep: e.target.value, arr: v.arr < e.target.value ? e.target.value : v.arr })} /></div>
      <div className="filter"><label htmlFor={`${id}-arr`}>Arrival date</label>
        <input id={`${id}-arr`} type="date" value={v.arr} onChange={(e) => set({ ...v, arr: e.target.value })} /></div>
    </fieldset>
  );
  const o = other.trim().toUpperCase();
  return (
    <Dialog title="Add return flight" onClose={onClose} wide>
      <form onSubmit={submit}>
        <fieldset className="note-details">
          <legend>Segments</legend>
          <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="radio" name="legs" checked={legs === 2} onChange={() => setLegs(2)} style={{ minHeight: 0 }} />Return (2 segments)</label>
          <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="radio" name="legs" checked={legs === 1} onChange={() => setLegs(1)} style={{ minHeight: 0 }} />Single segment</label>
          <div className="filter"><label htmlFor="rt-other">Other airport</label>
            <input id="rt-other" maxLength={4} style={{ width: 80 }} placeholder="DOH" value={other} onChange={(e) => setOther(e.target.value.toUpperCase())} /></div>
          <div className="filter"><label htmlFor="rt-reg">Registration</label>
            <select id="rt-reg" value={reg} onChange={(e) => setReg(e.target.value)}>
              <option value="">Choose</option>{aircraft.map((a) => <option key={a.registration} value={a.registration}>{a.registration} ({a.aircraft_type})</option>)}
            </select></div>
          <div className="filter"><label htmlFor="rt-type">Type of flt</label>
            <select id="rt-type" value={type} onChange={(e) => setType(e.target.value as FlightType)}>
              <option value="SCHEDULE">Schedule</option><option value="CHARTER">Charter</option><option value="VIP">VIP</option></select></div>
        </fieldset>
        {legFields("Outbound", out, setOut, stationCode, o, "rt-out")}
        {legs === 2 && legFields("Return", back, (x) => { setBackTouched(true); setBack(x); }, o, stationCode, "rt-back")}
        {error && <div className="notice notice-bad" role="alert">{error}</div>}
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary">{legs === 2 ? "Add both legs" : "Add flight"}</button>
        </div>
      </form>
      <p className="muted">The legs are added to the log and selected, so you can add a service to both at once, or open each one's services. Then save.</p>
    </Dialog>
  );
}

function VerifyDialog({ count, onClose, onSubmit }: { count: number; onClose: () => void; onSubmit: (name: string) => Promise<unknown> }) {
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog title={`Verify ${count} flight(s)`} onClose={onClose}>
      <form onSubmit={async (e) => {
        e.preventDefault();
        if (name.trim().length < 2) { setError("Type the name of the person who verified."); return; }
        setBusy(true);
        try { await onSubmit(name.trim()); } catch (err) { setError((err as Error).message); setBusy(false); }
      }}>
        <p>The person named confirms that the services and quantities recorded were actually provided, and that the services marked "not used" were not.</p>
        <div className="field">
          <label htmlFor="verify-name">Verified by</label>
          <input id="verify-name" autoFocus maxLength={80} value={name} onChange={(e) => { setName(e.target.value); setError(""); }} placeholder="Full name" />
        </div>
        {error && <p className="field-error" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save verification"}</button>
        </div>
      </form>
    </Dialog>
  );
}

type PreviewRow = { excel_row: number; values: Partial<Values> & { excel_row: number; services?: Record<string, string> }; errors: { field: string; message: string }[]; action: string };
type Preview = { file_name: string; file_sha256: string; problems: string[]; rows: PreviewRow[]; valid: number; invalid: number };

function ImportDialog({ station, day, onClose, onDone }: { station: Station; day: string; onClose: () => void; onDone: (n: number) => void }) {
  const [fallback, setFallback] = useState(day);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const choose = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true); setError(""); setPreview(null);
    const form = new FormData();
    form.set("station_id", station.id); form.set("file", file);
    if (fallback) form.set("operating_date", fallback);
    try { setPreview(await api.upload<Preview>("/flight-logs/import/preview", form)); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const commit = async () => {
    if (!preview) return;
    setBusy(true); setError("");
    try {
      const good = preview.rows.filter((r) => !r.errors.length);
      const res = await api.post<{ imported: number }>("/flight-logs/import/commit", {
        station_id: station.id, operating_date: fallback || null, idempotency_key: `${preview.file_sha256.slice(0, 40)}-${fallback}-${good.length}`,
        rows: good.map((r) => r.values),
      });
      onDone(res.imported);
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };
  const codes = preview ? [...new Set(preview.rows.flatMap((r) => Object.keys(r.values.services ?? {})))] : [];

  return (
    <Dialog title={`Import flight log for ${station.code}`} onClose={onClose} wide>
      <p>Choose an Excel workbook (.xlsx). Each row is one flight with its own dates. Nothing is saved until you confirm the preview.{" "}
        <button className="btn-link" onClick={() => saveBlob("/flight-logs/import/template" + qs({ station_id: station.id }), `flight-log-template-${station.code}.xlsx`)}>Download the template for {station.code}</button></p>
      <div className="field">
        <label htmlFor="import-date">Date for rows that have no departure or arrival date</label>
        <input id="import-date" type="date" max={station.local_today} value={fallback} onChange={(e) => { setFallback(e.target.value); setPreview(null); }} />
      </div>
      <div className="field">
        <label htmlFor="import-file">Workbook</label>
        <input id="import-file" type="file" accept=".xlsx" onChange={(e) => choose(e.target.files?.[0])} />
      </div>
      {busy && <Loading label="Reading workbook" />}
      {error && <div className="notice notice-bad" role="alert">{error}</div>}
      {preview && (
        <>
          <div className={preview.invalid ? "notice" : "notice notice-info"} role="status">
            <strong>{preview.valid} row(s) ready, {preview.invalid} with errors.</strong>{" "}
            {preview.invalid > 0 && "Rows with errors are not imported. Correct them in the workbook and import again, or import the valid rows now and enter the others by hand."}
            {preview.problems.length > 0 && <ul>{preview.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
          </div>
          <div className="table-wrap" style={{ maxHeight: "46vh" }}>
            <table className="grid" aria-label="Import preview">
              <thead><tr>
                <th>Excel row</th><th>Result</th><th>Flight</th><th>Departure date</th><th>Arrival date</th><th>From</th><th>To</th><th>Registration</th><th>Scheduled</th>
                <th className="num">Total POB</th><th className="num">Nepali</th><th className="num">Infant</th>
                <th className="num">Cargo in</th><th className="num">Cargo out</th><th>Type of flt</th>
                {codes.map((c) => <th key={c} className="num">{c}</th>)}<th>Problems</th>
              </tr></thead>
              <tbody>
                {preview.rows.map((r) => {
                  const bad = (f: string) => r.errors.some((e) => e.field === f);
                  const td = (f: keyof Values, numeric = false) => <td className={`${numeric ? "num" : ""} ${bad(f) ? "neg" : ""}`}>{String(r.values[f] ?? "") || "(blank)"}</td>;
                  return (
                    <tr key={r.excel_row}>
                      <td>{r.excel_row}</td>
                      <td>{r.errors.length ? <Status value="FAILED" label="Error" /> : <Status value="SUCCEEDED" label={r.action === "update" ? "Will update" : "Will add"} />}</td>
                      {td("flight_number")}{td("departure_date")}{td("arrival_date")}{td("route_from")}{td("route_to")}{td("aircraft_reg")}{td("scheduled_local")}
                      {td("pax_pob", true)}{td("pax_nepali", true)}{td("pax_infant", true)}
                      {td("cargo_in_kg", true)}{td("cargo_out_kg", true)}{td("flight_type")}
                      {codes.map((c) => <td key={c} className={`num ${bad("services." + c) ? "neg" : ""}`}>{r.values.services?.[c] ?? ""}</td>)}
                      <td className="wrap">{r.errors.map((e) => e.message).join(" ")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="actions">
            <button className="btn" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary" disabled={busy || preview.valid === 0} onClick={commit}>Import {preview.valid} valid row(s)</button>
          </div>
        </>
      )}
    </Dialog>
  );
}
