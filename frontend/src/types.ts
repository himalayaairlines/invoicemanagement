export type Me = {
  id: string; email: string | null; username: string | null; must_change_password: boolean; full_name: string; role: string; all_stations: boolean; capabilities: string[];
  stations: StationRef[]; permissions: { currency: string; approve_limit: string | null; can_handoff: boolean }[];
  environment: string; demo: "stack" | "loaded" | null;
};
export type StationRef = { id: string; code: string; name: string; timezone: string };
export type ServiceType = { code: string; name: string; unit: string; sgha_section?: string; category?: string };
export type StationService = {
  code: string; name: string; unit: string; sgha_section: string; category: string; common: boolean;
  aircraft_types: string | null; vendor: string; contract: string; rate_status: string; on_quotation: boolean;
  min_quantity: string | null; round_up: boolean; contract_id: string; currency: string; adjustable: boolean; preselected: boolean;
  rate: string; basis: "UNIT" | "PERCENT"; quantity_from: string; percent: string | null;
  invoice_kind?: "" | "AIRPORT" | "GROUND_HANDLING";
  /** A rate by aircraft weight (landing charge): each weight band in force and its rate. */
  rate_bands?: { from: number | null; to: number | null; rate: string }[];
};
export type RateAdjustmentInfo = {
  id: string; contract_id: string; contract: string; code: string; label: string; percent: string;
  condition: "ALWAYS" | "CHARTER" | "VIP" | "ONE_LEG" | "PROMO" | "ATB_NO_LOAD" | "ATB_LOAD"; active: boolean; source_note: string;
};
export type FlightRow = {
  id: string; version: number; status: "DRAFT" | "SUBMITTED" | "VERIFIED" | "RETURNED"; return_reason: string | null;
  flight_number: string; movement: string; aircraft_reg: string; aircraft_type: string; scheduled_local: string;
  actual_local: string; scheduled_utc: string | null; actual_utc: string | null; actual_day_offset: number;
  pax_adult: number; pax_child: number; pax_infant: number; remarks: string; services: Record<string, string>;
  flight_type: "SCHEDULE" | "CHARTER" | "VIP"; mtow_kg: string; route_from: string; route_to: string;
  pax_nepali: string; pax_foreign: string; pax_transit?: string; pax_pob?: string; pax_saarc?: string; transit_sectors?: Record<string, string>; promo_period?: boolean; cargo_in_kg: string; cargo_out_kg: string;
  departure_date: string; arrival_date: string; one_leg_load: boolean; atb: "" | "NO_LOAD" | "LOAD";
  amounts: Record<string, string>; verified_by_name: string;
  amount?: string; amount_complete?: boolean; amount_draft?: boolean; cost_totals?: Record<string, string>;
  operating_date: string; station_code: string; service_quantity?: string; not_used: string[];
  service_notes: Record<string, string>; verified_at: string | null; service_not_used?: boolean; service_note?: string;
  verified_by?: string | null;
};
export type InvoiceSummary = {
  id: string; version: number; invoice_number: string; vendor: { id: string; code: string; name: string };
  station: { id: string; code: string; name: string }; period_start: string; period_end: string; currency: string;
  billed_total: string; expected_total: string | null; variance: string | null; approved_total: string | null;
  open_exceptions: number; status: string; return_reason: string | null; assignee: { id: string; name: string } | null;
  received_at: string; age_days: number; has_document: boolean; invoice_date: string; due_date: string | null;
  days_to_due: number | null; payment_terms_days: number | null; allowed_actions?: string[]; action_notes?: string[];
  overrides?: number;
};
export type InvoiceException = {
  id: string; kind: string; detail: string; status: "OPEN" | "RESOLVED"; resolution: string | null;
  resolution_note: string | null; resolved_by: string | null; resolved_at: string | null;
};
export type InvoiceLine = {
  id: string; line_no: number; service_code: string; service_name: string; unit: string; service_date: string;
  flight_number: string; quantity: string; unit_price: string; billed_amount: string; logged_quantity: string | null;
  billable_quantity: string | null; sgha_section: string;
  expected_amount: string | null; variance: string | null; approved_amount: string | null;
  rate: { unit_rate: string; contract: string; effective_from: string; effective_to: string | null; status: string;
          approved_by: string | null; source_note: string; on_quotation: boolean; min_quantity: string | null;
          round_up: boolean } | null;
  flight_records: FlightRow[]; exceptions: InvoiceException[];
};
export type InvoiceDetail = InvoiceSummary & {
  lines: InvoiceLine[]; tolerance: string; verified_by: string | null; approved_by: string | null;
  verified_at: string | null; approved_at: string | null;
  document: { id: string; filename: string; size_bytes: number } | null;
  events: { id: number; action: string; actor: string; comment: string | null; amount: string | null; currency: string | null; at: string }[];
  allowed_actions: string[]; action_notes: string[];
};
export type Page<T> = { items: T[]; total: number; page: number; page_size: number };
