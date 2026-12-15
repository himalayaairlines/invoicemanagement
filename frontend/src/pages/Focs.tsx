import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError, saveBlob } from "../api";
import { can, ErrorState, Loading, useMe, useToast } from "../ui";
import FocsSlot, { lastMonth } from "./FocsSlot";

/* FOCS: the Flight Dispatch day-to-day record and shift handover (FDPM Appendix 29), laid out and worked out like
   the dispatch team's own workbook. "Download Excel" gives that workbook with the day in it; "Upload Excel" reads one. */

type Flight = {
  date: string; flight_no: string; from: string; to: string; std: string; sta: string; resched: string; reg: string;
  door_close: string; out: string; off: string; on: string; in: string; pax: number | null; cargo: number | null; eet: string;
  rnp: boolean; vor: boolean; delay_details: string; delay_codes: string; remarks: string;
};
type FocsRecord = {
  header: { night_handover_by: string; day_takeover_by: string; day_handover_by: string; night_takeover_by: string; rev: string; wef: string };
  aircraft: { reg: string; mel: string; mel_note: string; cdl: string; cdl_note: string; note: string }[];
  checks: { label: string; value: string }[];
  metar: { station: string; check: string }[];
  contacts: { sn: string; title: string; name: string; contact1: string; contact2: string; tick: boolean }[];
  contact_note: string; flights: Flight[]; notes: string[]; cmp_template: string; abnormal_flights: number;
};
type DayData = { day: string; saved: boolean; record: FocsRecord; updated_at: string | null; updated_by: string | null };
type Parsed = { day: string | null; record: FocsRecord; file_name: string };

// ---- the workbook's formulas (see backend app/services/focs.py, which is tested against the workbook's own results) ----
const SEATS: Record<string, number> = { "9N-AJK": 144, "9N-ALM": 180, "9N-ALV": 180, "9N-ALW": 180 };
const A319 = ["9N-AJK"], A320 = ["9N-ALM", "9N-ALV", "9N-ALW"], FLEET = 4;
const REGS = ["9N-AJK", "9N-ALM", "9N-ALV", "9N-ALW"];
const DELAY_CODES = [11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29, 31, 32, 33, 34, 35, 36, 37, 38, 39, 41, 42, 43, 44,
  45, 46, 47, 48, 51, 52, 55, 56, 57, 58, 61, 62, 63, 64, 65, 66, 67, 68, 69, 71, 72, 73, 75, 76, 77, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92,
  93, 94, 95, 96, 97, 98, 99];
const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;
const TIME_KEYS = ["std", "sta", "resched", "door_close", "out", "off", "on", "in", "eet"] as const;

const mins = (t: string) => (TIME_RE.test(t) ? Number(t.slice(0, 2)) * 60 + Number(t.slice(3)) : 0);
const mod = (n: number, m: number) => ((n % m) + m) % m;

/** What a time typed as 1:25, 125 or 0125 means; "" if it is not a time. */
function normTime(s: string): string {
  const t = s.trim();
  if (!t) return "";
  let m = t.match(/^(\d{1,2}):(\d{2})$/) || t.match(/^(\d{1,2})(\d{2})$/);
  if (!m && /^\d{1,2}$/.test(t)) m = ["", t, "00"] as unknown as RegExpMatchArray;
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return t; // left as typed, shown as invalid
  return `${m[1].padStart(2, "0")}:${m[2]}`;
}

/** h:mm as the workbook shows it: hours without a leading zero, past 24 for totals, a minus for an early departure. */
function hm(minutes: number): string {
  const sign = minutes < 0 ? "-" : "", a = Math.abs(Math.round(minutes));
  return `${sign}${Math.floor(a / 60)}:${String(a % 60).padStart(2, "0")}`;
}
const pct = (v: number | null) => (v === null ? "#DIV/0!" : `${Math.round(v * 100)}%`);

function compute(r: FocsRecord) {
  const t = { sectors: 0, air: 0, block: 0, seats: 0, pax: 0, delayed: 0 };
  const codes: Record<string, number> = {};
  let cancelled = 0, a319 = 0, a320 = 0;
  const rows = r.flights.map((f) => {
    const air = mod(mins(f.on) - mins(f.off), 1440), block = mod(mins(f.in) - mins(f.out), 1440);
    const reg = f.reg.trim().toUpperCase();
    const seats: number | "NA" = reg in SEATS ? SEATS[reg] : "NA";
    const eta = mins(f.eet) + mins(f.off);
    let delay = mins(f.out) - mins(f.std);
    if (Math.abs(delay) > 720) delay = delay > 0 ? delay - 1440 : delay + 1440;
    const isCancelled = f.delay_details.trim().toUpperCase() === "XXD";
    const flag: 0 | 1 | "" = isCancelled ? 0 : delay <= 15 ? "" : 1;
    t.sectors += f.from ? 1 : 0; t.air += air; t.block += block; t.seats += seats === "NA" ? 0 : seats;
    t.pax += f.pax ?? 0; t.delayed += flag === 1 ? 1 : 0;
    cancelled += isCancelled ? 1 : 0;
    a319 += A319.includes(reg) ? block : 0;
    a320 += A320.includes(reg) ? block : 0;
    for (const c of DELAY_CODES) if (`,${f.delay_codes},`.toLowerCase().includes(`,${c},`)) codes[c] = (codes[c] ?? 0) + 1;
    return { air, block, seats, eta: mod(eta, 1440), metar: mod(eta - 60, 1440), delay, flag };
  });
  const operated = t.sectors - cancelled, normal = operated - t.delayed;
  return {
    rows, totals: t, codes,
    ops: { scheduled: t.sectors, operated, normal, abnormal: r.abnormal_flights || 0, cancelled, delayed: t.delayed,
           onTime: operated ? normal / operated : null, loadFactor: t.seats ? t.pax / t.seats : null,
           utilisation: t.block, perAircraft: t.block / FLEET, a319, a320 },
  };
}

const longDate = (iso: string) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-US",
  { weekday: "long", month: "long", day: "2-digit", year: "numeric", timeZone: "UTC" });
const shortDate = (iso: string) => {
  if (!iso) return "";
  const d = new Date(iso + "T00:00:00Z");
  return `${d.getUTCDate()}-${d.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" })}-${String(d.getUTCFullYear()).slice(2)}`;
};
const addDays = (iso: string, n: number) => new Date(Date.parse(iso + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);
const localToday = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };

// ---- small inputs that keep the sheet's cell look ----
function Cell({ value, onChange, disabled, label, className = "", wide, list }: {
  value: string; onChange: (v: string) => void; disabled: boolean; label: string; className?: string; wide?: boolean; list?: string;
}) {
  return <input className={`fx-in ${className}`} value={value} disabled={disabled} aria-label={label} list={list}
                style={wide ? { width: "100%" } : undefined} onChange={(e) => onChange(e.target.value)} />;
}
function NilYes({ value, onChange, disabled, label }: { value: string; onChange: (v: string) => void; disabled: boolean; label: string }) {
  return (
    <select className={`fx-in fx-nil ${value === "YES" ? "fx-yes" : ""}`} value={value} disabled={disabled} aria-label={label}
            onChange={(e) => onChange(e.target.value)}>
      {!["", "NIL", "YES"].includes(value) && <option value={value}>{value}</option>}
      <option value="" /> <option value="NIL">NIL</option> <option value="YES">YES</option>
    </select>
  );
}

/** FOCS: the day-to-day record and shift handover, and the Main calculation (the month's slot report). */
export default function Focs() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") === "main" ? "main" : "day";
  const month = /^\d{4}-\d{2}$/.test(params.get("month") ?? "") ? params.get("month")! : lastMonth();
  return (
    <>
      <nav className="tabs focs-sections" aria-label="FOCS sections" style={{ background: "none", padding: 0, marginBottom: 10 }}>
        <button aria-pressed={view === "day"} onClick={() => setParams({})}>Day to day record</button>
        <button aria-pressed={view === "main"} onClick={() => setParams({ view: "main", month })}>Main calculation</button>
      </nav>
      {view === "main" ? <FocsSlot month={month} onMonth={(m) => setParams({ view: "main", month: m })} /> : <FocsDay />}
    </>
  );
}

function FocsDay() {
  const me = useMe();
  const toast = useToast();
  const qc = useQueryClient();
  const editable = can(me, "focs.edit");
  const [params, setParams] = useSearchParams();
  const day = /^\d{4}-\d{2}-\d{2}$/.test(params.get("day") ?? "") ? params.get("day")! : localToday();
  const q = useQuery({ queryKey: ["focs", day], queryFn: () => api.get<DayData>(`/focs/days/${day}`) });
  const [record, setRecord] = useState<FocsRecord | null>(null);
  const [base, setBase] = useState("");
  const [banner, setBanner] = useState<{ tone: "info" | "bad"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const uploaded = useRef<{ day: string; record: FocsRecord; file: string } | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!q.data || q.data.day !== day) return;
    const fromServer = JSON.stringify(q.data.record);
    if (uploaded.current?.day === day) {
      const u = uploaded.current;
      uploaded.current = null;
      setRecord(u.record);
      setBase(fromServer);
      setBanner({ tone: "info", text: `Loaded ${u.file} for ${longDate(day)}. Check it, then Save.` +
        (q.data.saved ? ` Saving replaces this day as saved by ${q.data.updated_by}.` : "") });
    } else {
      setRecord(q.data.record);
      setBase(fromServer);
    }
  }, [q.data, day]);

  const dirty = record !== null && JSON.stringify(record) !== base;
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty) e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const calc = useMemo(() => (record ? compute(record) : null), [record]);
  const badTimes = useMemo(() => {
    const out = new Set<string>();
    record?.flights.forEach((f, i) => TIME_KEYS.forEach((k) => { if (f[k] && !TIME_RE.test(f[k])) out.add(`${i}.${k}`); }));
    return out;
  }, [record]);

  const goTo = (d: string) => {
    if (!d || d === day) return;
    if (dirty && !window.confirm("Your changes to this day are not saved. Leave without saving?")) return;
    setBanner(null);
    setRecord(null);
    setParams({ day: d });
  };

  const set = (fn: (r: FocsRecord) => void) => setRecord((r) => { if (!r) return r; const n = structuredClone(r); fn(n); return n; });
  const setFlight = (i: number, k: keyof Flight, v: unknown) => set((r) => { (r.flights[i] as any)[k] = v; });

  const save = async () => {
    if (!record || !q.data) return;
    if (badTimes.size) { setBanner({ tone: "bad", text: `${badTimes.size} time(s) are not valid (use HH:MM, e.g. 01:25). They are marked in red.` }); return; }
    setSaving(true);
    try {
      const saved = await api.put<DayData>(`/focs/days/${day}`, { record, base_updated_at: q.data.updated_at });
      qc.setQueryData(["focs", day], saved);
      qc.invalidateQueries({ queryKey: ["focs-days"] });
      setRecord(saved.record);
      setBase(JSON.stringify(saved.record));
      setBanner(null);
      toast(`Saved ${longDate(day)}.`);
    } catch (e) {
      setBanner({ tone: "bad", text: (e as ApiError).message });
    } finally {
      setSaving(false);
    }
  };

  const upload = async (file: File | undefined) => {
    if (!file) return;
    if (dirty && !window.confirm("Your changes to this day are not saved. Replace them with the file?")) return;
    const form = new FormData();
    form.append("file", file);
    try {
      const p = await api.upload<Parsed>("/focs/parse", form);
      const target = p.day ?? day;
      if (target === day && q.data) {
        uploaded.current = null;
        setRecord(p.record);
        setBanner({ tone: "info", text: `Loaded ${file.name} for ${longDate(day)}. Check it, then Save.` +
          (q.data.saved ? ` Saving replaces this day as saved by ${q.data.updated_by}.` : "") });
      } else {
        uploaded.current = { day: target, record: p.record, file: file.name };
        setRecord(null);
        setParams({ day: target });
      }
    } catch (e) {
      setBanner({ tone: "bad", text: `${file.name}: ${(e as ApiError).message}` });
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const download = () => {
    if (dirty) { setBanner({ tone: "info", text: "Save first: the download is the day as saved." }); return; }
    saveBlob(`/focs/days/${day}/excel`, `FOCS-${day}.xlsx`).catch((e) => toast(`Download failed: ${e.message}`, "bad"));
  };

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const ro = !editable;

  return (
    <div className="focs-page">
      <div className="page-head">
        <div>
          <h1>FOCS</h1>
          <p className="muted" style={{ margin: 0 }}>Flight dispatch day to day record and shift handover</p>
        </div>
        <div className="toolbar">
          <button className="btn" onClick={() => goTo(addDays(day, -1))} aria-label="Previous day">‹</button>
          <input type="date" className="fx-date" value={day} onChange={(e) => goTo(e.target.value)} aria-label="Day" />
          <button className="btn" onClick={() => goTo(addDays(day, 1))} aria-label="Next day">›</button>
          {editable && <>
            <input ref={fileInput} type="file" accept=".xlsx" hidden onChange={(e) => upload(e.target.files?.[0])} />
            <button className="btn" onClick={() => fileInput.current?.click()}>Upload Excel</button>
          </>}
          <button className="btn" onClick={download} disabled={!q.data}>Download Excel</button>
          {editable && <button className="btn btn-primary" onClick={save} disabled={!dirty || saving}>{saving ? "Saving…" : "Save"}</button>}
        </div>
      </div>
      <p className="muted fx-status" role="status">
        {!q.data ? "" : dirty ? "Unsaved changes" : q.data.saved
          ? `Saved by ${q.data.updated_by}, ${new Date(q.data.updated_at!).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}`
          : "Not saved yet: started from the last day's handover, with no flights."}
      </p>
      {banner && <div className={banner.tone === "bad" ? "notice notice-bad" : "notice notice-info"} role={banner.tone === "bad" ? "alert" : "status"}>{banner.text}</div>}
      {!record || !calc ? <Loading label="Loading the day" /> : (
        <div className="fx-sheet">
          <Top r={record} set={set} ro={ro} day={day} />
          <Movement r={record} calc={calc} setFlight={setFlight} ro={ro} bad={badTimes} day={day} />
          <Notes r={record} set={set} ro={ro} />
          <Operational r={record} calc={calc} set={set} ro={ro} day={day} />
        </div>
      )}
    </div>
  );
}

type SetFn = (fn: (r: FocsRecord) => void) => void;

function Top({ r, set, ro, day }: { r: FocsRecord; set: SetFn; ro: boolean; day: string }) {
  const h = r.header;
  const hcell = (k: keyof FocsRecord["header"], label: string, tone: string) =>
    <Cell value={h[k]} disabled={ro} label={label} className={`fx-center ${tone}`} wide onChange={(v) => set((n) => { n.header[k] = v; })} />;
  return (
    <section className="fx-top" aria-label="Shift handover">
      <div className="fx-title">
        <div className="fx-title-1">FLIGHT DISPATCH PROCESS MANUAL</div>
        <div className="fx-title-2">Appendix 29</div>
        <div className="fx-title-1">FLIGHT DISPATCH DAY TO DAY RECORD AND SHIFT HANDOVER</div>
      </div>
      <table className="fx-t fx-handover">
        <tbody>
          <tr><th>Duty Handover by<small>N1 /N2 (Night Shift)</small></th><td className="fx-yellow">{hcell("night_handover_by", "Night shift: duty handover by", "fx-yellow")}</td>
            <th>Duty Takeover by<small>D1 /D2 (Day Shift)</small></th><td className="fx-green">{hcell("day_takeover_by", "Day shift: duty takeover by", "fx-green")}</td>
            <td className="fx-big">{hcell("rev", "Revision", "fx-bold")}</td><td rowSpan={2} className="fx-gold fx-focal">Flight Ops Focal Person of Contact</td></tr>
          <tr><th>Duty handover by<small>D1 /D2 (Day Shift)</small></th><td className="fx-green">{hcell("day_handover_by", "Day shift: duty handover by", "fx-green")}</td>
            <th>Duty Takeover by<small>N1 /N2 (Night Shift)</small></th><td className="fx-yellow">{hcell("night_takeover_by", "Night shift: duty takeover by", "fx-yellow")}</td>
            <td className="fx-big">{hcell("wef", "Effective from", "fx-bold")}</td></tr>
        </tbody>
      </table>
      <div className="fx-dateband"><span>Date</span><strong>{longDate(day)}</strong></div>
      <div className="fx-three">
        <div>
          <table className="fx-t">
            <thead><tr><th className="fx-greenpale">AIRCRAFT</th><th className="fx-greenpale" colSpan={2}>MEL</th><th className="fx-greenpale" colSpan={2}>CDL</th><th className="fx-greenpale" /></tr></thead>
            <tbody>{r.aircraft.map((a, i) => (
              <tr key={i}>
                <td className="fx-bold fx-center">{a.reg}</td>
                <td><NilYes value={a.mel} disabled={ro} label={`${a.reg} MEL`} onChange={(v) => set((n) => { n.aircraft[i].mel = v; })} /></td>
                <td><Cell value={a.mel_note} disabled={ro} label={`${a.reg} MEL note`} onChange={(v) => set((n) => { n.aircraft[i].mel_note = v; })} /></td>
                <td><NilYes value={a.cdl} disabled={ro} label={`${a.reg} CDL`} onChange={(v) => set((n) => { n.aircraft[i].cdl = v; })} /></td>
                <td><Cell value={a.cdl_note} disabled={ro} label={`${a.reg} CDL note`} onChange={(v) => set((n) => { n.aircraft[i].cdl_note = v; })} /></td>
                <td className="fx-greenpale"><Cell value={a.note} disabled={ro} label={`${a.reg} note`} onChange={(v) => set((n) => { n.aircraft[i].note = v; })} /></td>
              </tr>))}
              <tr><td colSpan={6} className="fx-yellow fx-bold fx-center fx-italic">IF YES , CHECK ACTIVE MEL / CDL FILE</td></tr>
              <tr><td colSpan={6} className="fx-gold fx-bold fx-center">CHECK BEFORE SHIFT TAKE-OVER</td></tr>
              {r.checks.map((c, i) => (
                <tr key={i}><td className="fx-center fx-bold">{i + 1}</td><td colSpan={4} className="fx-bold fx-small">{c.label}</td>
                  <td><NilYes value={c.value} disabled={ro} label={c.label} onChange={(v) => set((n) => { n.checks[i].value = v; })} /></td></tr>))}
              <tr><td colSpan={6} className="fx-yellow fx-bold fx-center fx-small">IF YES , CHECK AND TAKE THE BRIEFING ON OII/FCN, DETAILE SHIFT HANDOVER , COMMUNICATION LOG,</td></tr>
            </tbody>
          </table>
        </div>
        <div>
          <table className="fx-t">
            <thead><tr><th colSpan={2} className="fx-grey">One Hours Prior to ETA Check Trend METAR FOR (Past 3 Hours)</th></tr></thead>
            <tbody>{r.metar.map((m, i) => (
              <tr key={i}>
                <td style={{ width: "28%" }}><Cell value={m.station} disabled={ro} wide className="fx-center" label={`METAR row ${i + 1} station`} onChange={(v) => set((n) => { n.metar[i].station = v; })} /></td>
                <td className={i === 0 ? "fx-gold" : i === 1 ? "fx-sky" : ""}><Cell value={m.check} disabled={ro} wide className="fx-center" label={`METAR row ${i + 1} stations to check`} onChange={(v) => set((n) => { n.metar[i].check = v; })} /></td>
              </tr>))}</tbody>
          </table>
        </div>
        <div>
          <table className="fx-t">
            <thead>
              <tr><th colSpan={5} className="fx-goldpale">IOCC IMMEDIATE ( EMERGENCY) CONTACT LIST (Refer : FDPM Appendix-03)</th><th className="fx-goldpale">Please Tick</th></tr>
              <tr><th>S.N.</th><th>Title</th><th>Name</th><th>Contact -1</th><th>Contact-2</th><th /></tr>
            </thead>
            <tbody>{r.contacts.map((c, i) => {
              const heading = !c.title && !c.contact1 && /delegates/i.test(c.sn);
              const upd = (k: "sn" | "title" | "name" | "contact1" | "contact2") => (v: string) => set((n) => { n.contacts[i][k] = v; });
              return heading ? (
                <tr key={i}><td colSpan={5} className="fx-bold fx-italic fx-center"><Cell value={c.sn} disabled={ro} wide className="fx-center fx-bold fx-italic" label={`Contact row ${i + 1}`} onChange={upd("sn")} /></td>
                  <td><input type="checkbox" checked={c.tick} disabled={ro} aria-label={`Tick ${c.sn}`} onChange={(e) => set((n) => { n.contacts[i].tick = e.target.checked; })} /></td></tr>
              ) : (
                <tr key={i}>
                  <td style={{ width: 34 }}><Cell value={c.sn} disabled={ro} wide className="fx-center" label={`Contact row ${i + 1} S.N.`} onChange={upd("sn")} /></td>
                  <td><Cell value={c.title} disabled={ro} wide className="fx-center fx-bold" label={`Contact row ${i + 1} title`} onChange={upd("title")} /></td>
                  <td className="fx-greenpale"><Cell value={c.name} disabled={ro} wide className="fx-center fx-bold" label={`Contact row ${i + 1} name`} onChange={upd("name")} /></td>
                  <td className="fx-greenpale"><Cell value={c.contact1} disabled={ro} wide className="fx-center fx-bold" label={`Contact row ${i + 1} contact 1`} onChange={upd("contact1")} /></td>
                  <td><Cell value={c.contact2} disabled={ro} wide className="fx-center" label={`Contact row ${i + 1} contact 2`} onChange={upd("contact2")} /></td>
                  <td className="fx-center"><input type="checkbox" checked={c.tick} disabled={ro} aria-label={`Tick ${c.title || c.name || `row ${i + 1}`}`} onChange={(e) => set((n) => { n.contacts[i].tick = e.target.checked; })} /></td>
                </tr>);
            })}
              <tr><td className="fx-goldpale fx-center">Note</td>
                <td colSpan={5} className="fx-blue fx-bold"><textarea className="fx-in fx-area" rows={2} value={r.contact_note} disabled={ro} aria-label="Contact list note"
                  onChange={(e) => set((n) => { n.contact_note = e.target.value; })} /></td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function Movement({ r, calc, setFlight, ro, bad, day }: {
  r: FocsRecord; calc: ReturnType<typeof compute>; setFlight: (i: number, k: keyof Flight, v: unknown) => void; ro: boolean; bad: Set<string>; day: string;
}) {
  const time = (i: number, k: (typeof TIME_KEYS)[number], tone: string) => (
    <td className={tone}>
      <input className={`fx-in fx-time ${bad.has(`${i}.${k}`) ? "fx-bad" : ""} ${k === "resched" ? "fx-red" : ""}`} value={r.flights[i][k]} disabled={ro}
             aria-label={`Flight ${i + 1} ${k.replace("_", " ")}`} placeholder="" inputMode="numeric"
             onChange={(e) => setFlight(i, k, e.target.value)} onBlur={(e) => setFlight(i, k, normTime(e.target.value))} />
    </td>);
  const text = (i: number, k: keyof Flight, tone: string, label: string, cls = "") => (
    <td className={tone}><input className={`fx-in ${cls}`} value={(r.flights[i][k] as string) ?? ""} disabled={ro} aria-label={`Flight ${i + 1} ${label}`}
      onChange={(e) => setFlight(i, k, k === "from" || k === "to" ? e.target.value.toUpperCase() : e.target.value)} /></td>);
  const num = (i: number, k: "pax" | "cargo", tone: string) => (
    <td className={tone}><input className="fx-in fx-center" value={r.flights[i][k] ?? ""} disabled={ro} inputMode="numeric" aria-label={`Flight ${i + 1} ${k}`}
      onChange={(e) => { const v = e.target.value.replace(/[^\d.]/g, ""); setFlight(i, k, v === "" ? null : Number(v)); }} /></td>);
  const t = calc.totals;
  return (
    <section aria-label="Flight movement" className="fx-move-wrap">
      <table className="fx-t fx-move">
        <thead>
          <tr><th colSpan={30} className="fx-bluepale fx-left">FLIGHT MOVEMENT</th></tr>
          <tr>
            <th rowSpan={2}>DATE</th><th rowSpan={2}>FLT NO.</th><th rowSpan={2} colSpan={2}>SECTOR</th><th rowSpan={2}>STD</th><th rowSpan={2}>STA</th>
            <th rowSpan={2}>RESCH TIME</th><th rowSpan={2} className="fx-blue2">A/C</th><th colSpan={5}>ALL THE TIMINGS IN UTC</th>
            <th rowSpan={2}>AIR TIME</th><th rowSpan={2}>BLK TIME</th><th rowSpan={2}>SEAT OFFERED</th><th className="fx-blue2">PAX</th><th className="fx-blue2">CARGO</th>
            <th rowSpan={2} className="fx-blue1">EET</th><th rowSpan={2} className="fx-green">ETA</th><th rowSpan={2}>TREND METAR CHECK 01 HRS PRIOR TO ETA</th>
            <th colSpan={2}>APCH</th><th>TOTAL DELAY</th><th rowSpan={2}>TOTAL DELAY ABOVE 15 MIN</th><th>DELAY DETAILS</th><th rowSpan={2}>PUT DLY CODE ONLY WITH COMMA</th><th rowSpan={2}>REMARKS</th>
          </tr>
          <tr><th>DOOR CLOSE</th><th>OUT</th><th>OFF</th><th>ON</th><th>IN</th><th className="fx-blue2">ADULT</th><th className="fx-blue2">IN KGS</th><th>RNP</th><th>VOR</th><th>TIME</th>
            <th>MENTION XXD FOR CANCELED FLT</th></tr>
        </thead>
        <tbody>
          {r.flights.map((f, i) => {
            const c = calc.rows[i];
            const dl = c.delay > 0 ? "fx-cf-red" : c.delay === 0 ? "fx-cf-yellow" : "fx-cf-green";
            return (
              <tr key={i}>
                <td className="fx-green"><input type="date" className="fx-in fx-dayin" value={f.date} disabled={ro} aria-label={`Flight ${i + 1} date`}
                  title={shortDate(f.date)} onChange={(e) => setFlight(i, "date", e.target.value)}
                  onFocus={() => { if (!f.date && !ro) setFlight(i, "date", day); }} /></td>
                {text(i, "flight_no", "fx-orange", "flight number", "fx-center fx-red")}
                {text(i, "from", "fx-orange", "from", "fx-center fx-red")}
                {text(i, "to", "fx-orange", "to", "fx-center fx-red")}
                {time(i, "std", "fx-gold")}{time(i, "sta", "fx-gold")}{time(i, "resched", "fx-gold")}
                <td className="fx-blue2"><select className="fx-in fx-center fx-reg" value={f.reg} disabled={ro} aria-label={`Flight ${i + 1} aircraft`}
                  onChange={(e) => setFlight(i, "reg", e.target.value)}>
                  <option value="" />{!REGS.includes(f.reg) && f.reg && <option value={f.reg}>{f.reg}</option>}
                  {REGS.map((x) => <option key={x} value={x}>{x}</option>)}</select></td>
                {time(i, "door_close", "")}{time(i, "out", "")}{time(i, "off", "")}{time(i, "on", "")}{time(i, "in", "")}
                <td className="fx-orange fx-calc">{hm(c.air)}</td>
                <td className="fx-orange fx-calc">{hm(c.block)}</td>
                <td className="fx-calc">{c.seats}</td>
                {num(i, "pax", "fx-blue2")}{num(i, "cargo", "fx-blue2")}
                {time(i, "eet", "fx-blue1")}
                <td className="fx-green fx-calc">{hm(c.eta)}</td>
                <td className="fx-calc">{hm(c.metar)}</td>
                <td className="fx-center"><input type="checkbox" checked={f.rnp} disabled={ro} aria-label={`Flight ${i + 1} RNP approach`} onChange={(e) => setFlight(i, "rnp", e.target.checked)} /></td>
                <td className="fx-center"><input type="checkbox" checked={f.vor} disabled={ro} aria-label={`Flight ${i + 1} VOR approach`} onChange={(e) => setFlight(i, "vor", e.target.checked)} /></td>
                <td className={`fx-calc ${dl}`}>{hm(c.delay)}</td>
                <td className="fx-calc">{c.flag === "" ? "" : c.flag}</td>
                {text(i, "delay_details", "", "delay details (XXD if cancelled)", "fx-wide")}
                {text(i, "delay_codes", "", "delay codes, comma separated", "fx-center")}
                {text(i, "remarks", "", "remarks", "fx-wide")}
              </tr>);
          })}
          <tr className="fx-total">
            <td /><td /><td className="fx-center">{t.sectors}</td><td colSpan={10} />
            <td className="fx-calc">{hm(t.air)}</td><td className="fx-calc">{hm(t.block)}</td><td className="fx-calc">{t.seats}</td><td className="fx-calc">{t.pax}</td>
            <td colSpan={7} /><td className="fx-calc">{t.delayed}</td><td colSpan={3} />
          </tr>
        </tbody>
      </table>
    </section>
  );
}

function Notes({ r, set, ro }: { r: FocsRecord; set: SetFn; ro: boolean }) {
  return (
    <section aria-label="Notes" className="fx-notes">
      <table className="fx-t">
        <tbody>
          {r.notes.map((n, i) => (
            <tr key={i}><td className="fx-center" style={{ width: 40 }}>{i + 1}</td>
              <td className={i === 0 ? "fx-yellow" : ""}><textarea className="fx-in fx-area fx-bold" rows={i === 2 ? 1 : 2} value={n} disabled={ro}
                aria-label={`Note ${i + 1}`} onChange={(e) => set((x) => { x.notes[i] = e.target.value; })} /></td></tr>))}
          <tr><td className="fx-bold fx-center fx-small">CMP CALL OUT MESSAGE TEMPLATE: (CMM 3.2.4)</td>
            <td><textarea className="fx-in fx-area fx-center" rows={5} value={r.cmp_template} disabled={ro} aria-label="CMP call out message template"
              onChange={(e) => set((x) => { x.cmp_template = e.target.value; })} /></td></tr>
        </tbody>
      </table>
    </section>
  );
}

function Operational({ r, calc, set, ro, day }: { r: FocsRecord; calc: ReturnType<typeof compute>; set: SetFn; ro: boolean; day: string }) {
  const o = calc.ops;
  const rows: [string, string | number][] = [
    ["H9 Scheduele Flights", o.scheduled], ["Operated Flights", o.operated], ["Normal Flights", o.normal], ["Abnormal Flights", o.abnormal],
    ["Cancelled Flight", o.cancelled], ["Delay Flight ( More than 15 Min)", o.delayed], ["On Time Performance", pct(o.onTime)],
    ["Load Factor", pct(o.loadFactor)], ["Aircraft Total Utilization", hm(o.utilisation)], ["Per Aircraft  Utilization (Based on 04 AC)", hm(o.perAircraft)],
  ];
  const codes = Object.entries(calc.codes);
  return (
    <section className="fx-ops" aria-label="Operational data">
      <table className="fx-t fx-opstable">
        <thead><tr><th colSpan={3} className="fx-serif">Operational Data</th></tr>
          <tr><td className="fx-center">On</td><td className="fx-goldpale fx-center">{longDate(day)}</td><td /></tr></thead>
        <tbody>
          {rows.map(([label, value], i) => (
            <tr key={label}><td className="fx-center">{i + 1}</td><td className={i === 9 ? "fx-small" : ""}>{label}</td>
              <td className={`fx-center ${i === 4 ? "fx-redfill" : ""}`}>
                {i === 3 ? <input className="fx-in fx-center" style={{ width: 48 }} value={r.abnormal_flights} disabled={ro} inputMode="numeric" aria-label="Abnormal flights"
                  onChange={(e) => set((x) => { x.abnormal_flights = Number(e.target.value.replace(/\D/g, "")) || 0; })} /> : value}</td></tr>))}
          <tr className="fx-gap"><td colSpan={3} /></tr>
          <tr><td /><td>A319 Total Utilization</td><td className="fx-center">{hm(o.a319)}</td></tr>
          <tr><td /><td>A320 Total Utilization</td><td className="fx-center">{hm(o.a320)}</td></tr>
        </tbody>
      </table>
      <table className="fx-t fx-codes">
        <thead><tr><th colSpan={2}>Delay codes of the day</th></tr><tr><th>Code</th><th>Flights</th></tr></thead>
        <tbody>
          {codes.length ? codes.map(([c, n]) => <tr key={c}><td className="fx-center">{c}</td><td className="fx-center">{n}</td></tr>)
            : <tr><td colSpan={2} className="muted fx-center">None</td></tr>}
        </tbody>
      </table>
      <p className="muted fx-small" style={{ maxWidth: 360 }}>
        Worked out as in the Excel: on-time performance is normal ÷ operated flights, load factor is pax ÷ seats offered,
        and a flight counts as delayed when OUT is more than 15 minutes after STD (XXD marks a cancelled flight).
      </p>
    </section>
  );
}
