import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, money, saveBlob } from "../api";
import { can, Dialog, ErrorState, Loading, useMe, useToast } from "../ui";
import { useColumnFilters, type FilterColumn } from "./ColumnFilter";

/* FOCS, Main calculation: the month's GROUND TIME / SLOT UTILIZATION report, laid out and worked out like the dispatch
   team's workbook (times in UTC). Every box can be edited and saved; the edit log lists each change. The DXB tab checks
   late arrival (ARR AFTER) and extended ground time under dnata's Annex B 1.13 and 1.14 against the DXB flight log. */

const FIELDS = ["date", "flight", "from", "to", "std", "sta", "resched", "reg", "dc", "out", "off", "on", "in", "note"] as const;
type Field = typeof FIELDS[number];
type Row = Record<Field, string> & { id: string };
type SlotRow = Row & { ground_time: number | null; arr_before: number | null; late: number | null };
type Turn = {
  date: string; local_date: string; arr_flight: string; dep_flight: string; reg: string; sta: string; ata: string; std: string; atd: string;
  late_min: number; late_band: string | null; late_pct: number; scheduled_gt: number; actual_gt: number; extended: number; grounded_hours: number;
  in_flight_log?: boolean; logged_band?: string | null; logged_hours?: number; turn_rate?: string | null; expected_amount?: string | null; problems?: string[];
};
type SlotData = {
  month: string; rows: SlotRow[]; file_name: string; warnings: string[]; updated_by?: string; updated_at?: string;
  dubai: { station: { id: string; code: string } | null; turns: Turn[]; issues: Turn[] };
};
type LogRow = { at: string; by: string; action: string; row: string; field: string; from: string; to: string };
type RowError = { index: number; field: string; message: string };

const BAND: Record<string, string> = { DN_LATE_16: "10%", DN_LATE_60: "30%", DN_LATE_121: "40%", DN_LATE_241: "50%" };
const TIMES: Field[] = ["std", "sta", "resched", "dc", "out", "off", "on", "in"];
const WIDTH: Partial<Record<Field, number>> = { date: 92, flight: 70, from: 46, to: 46, reg: 66, note: 150 };
const HEAD: Record<Field, string> = { date: "DATE", flight: "FLT NO", from: "FROM", to: "TO", std: "STD", sta: "STA", resched: "Resched.", reg: "A/C",
  dc: "DC", out: "O", off: "OFF", on: "ON", in: "IN", note: "Remark" };
const hm = (m: number | null | undefined) => m == null ? "" : `${m < 0 ? "-" : ""}${Math.floor(Math.abs(m) / 60)}:${String(Math.abs(m) % 60).padStart(2, "0")}`;
const hms = (m: number | null | undefined) => m == null ? "" : `${hm(m)}:00`;
const dayShort = (d: string) => /^\d{4}-\d{2}-\d{2}$/.test(d)
  ? new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "2-digit", timeZone: "UTC" }).replace(/ /g, "-") : d;
const monthName = (m: string) => new Date(m.slice(0, 7) + "-01T00:00:00Z").toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const lastMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); };
const newId = () => Math.random().toString(36).slice(2, 12);

// ---- the workbook's formulas (the same as backend app/services/slot_report.py, tested against the workbook's results) ----
const mins = (t: string) => { const m = /^(\d{1,2}):(\d{2})$/.exec(t.trim()); return m && +m[1] < 24 && +m[2] < 60 ? +m[1] * 60 + +m[2] : null; };
const after = (a: number, b: number) => ((b - a) % 1440 + 1440) % 1440;
const signed = (a: number, b: number) => { const d = after(a, b); return d > 720 ? d - 1440 : d; };
const turnsBack = (rows: Row[], i: number) => {
  if (i + 1 >= rows.length || rows[i].note) return false;
  const a = rows[i], b = rows[i + 1];
  return a.to !== "KTM" && b.from === a.to && (!a.reg || !b.reg || a.reg === b.reg);
};
function compute(rows: Row[]): SlotRow[] {
  return rows.map((r, i) => {
    const c = { ground_time: null as number | null, arr_before: null as number | null, late: null as number | null };
    const inn = mins(r.in), sta = mins(r.sta);
    const out = i + 1 < rows.length ? mins(rows[i + 1].out) : null;
    if (turnsBack(rows, i) && inn !== null && out !== null) c.ground_time = after(inn, out);
    if (inn !== null && sta !== null && !r.note) { const d = signed(sta, inn); if (d < 0) c.arr_before = -d; else c.late = d; }
    return { ...r, ...c };
  });
}

export default function FocsSlot({ month, onMonth }: { month: string; onMonth: (m: string) => void }) {
  const me = useMe();
  const toast = useToast();
  const qc = useQueryClient();
  const editable = can(me, "focs.edit");
  const key = ["focs-slot", month];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<SlotData>(`/focs/slot/${month}`) });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<"report" | "dxb" | "log">("report");
  const [clearing, setClearing] = useState(false);
  const [draft, setDraft] = useState<Row[] | null>(null);
  const [rowErrors, setRowErrors] = useState<RowError[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const log = useQuery({ queryKey: [...key, "log"], enabled: view === "log", queryFn: () => api.get<LogRow[]>(`/focs/slot/${month}/log`) });

  const saved = useMemo(() => (q.data?.rows ?? []).map((r) => Object.fromEntries([...FIELDS, "id"].map((f) => [f, (r as Row)[f as Field | "id"] ?? ""])) as Row), [q.data]);
  useEffect(() => { setDraft(null); setRowErrors([]); }, [q.data, month]);
  const rows = draft ?? saved;
  const worked = useMemo(() => compute(rows), [rows]);
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(saved);

  const took = async (data: SlotData, text: string) => {
    await qc.cancelQueries({ queryKey: key });     // a load still running must not put back the month as it was
    qc.setQueryData(key, data);
    qc.invalidateQueries({ queryKey: [...key, "log"] });
    toast(text);
  };
  const upload = async (file?: File) => {
    if (!file) return;
    setBusy(true); setError("");
    const form = new FormData();
    form.append("file", file);
    try { await took(await api.upload<SlotData>(`/focs/slot/${month}/import`, form), `${file.name} imported for ${monthName(month)}.`); }
    catch (e) { setError(`${file.name}: ${(e as ApiError).message}`); }
    finally { setBusy(false); if (input.current) input.current.value = ""; }
  };
  const save = async () => {
    if (!draft) return;
    setBusy(true); setError(""); setRowErrors([]);
    try { await took(await api.put<SlotData>(`/focs/slot/${month}`, { rows: draft, updated_at: q.data?.updated_at ?? null }), "Saved. The changes are in the edit log."); }
    catch (e) {
      const err = e as ApiError;
      setRowErrors((err.data?.detail?.row_errors as RowError[] | undefined) ?? []);
      setError(err.message);
    } finally { setBusy(false); }
  };
  const clear = async () => {
    setBusy(true); setError("");
    try { await api.del(`/focs/slot/${month}`); await q.refetch(); qc.invalidateQueries({ queryKey: [...key, "log"] }); toast(`${monthName(month)} cleared.`); }
    catch (e) { setError((e as ApiError).message); }
    finally { setBusy(false); setClearing(false); }
  };
  const edit = (id: string, f: Field, v: string) => setDraft((d) => (d ?? saved).map((r) => r.id === id ? { ...r, [f]: TIMES.includes(f) || f === "date" || f === "note" ? v : v.toUpperCase() } : r));
  const addAfter = (id: string | null) => setDraft((d) => {
    const list = [...(d ?? saved)];
    const at = id === null ? list.length : list.findIndex((r) => r.id === id) + 1;
    const prev = list[at - 1];
    const blank = Object.fromEntries(FIELDS.map((f) => [f, ""])) as Record<Field, string>;
    list.splice(at, 0, { ...blank, id: newId(), date: prev?.date ?? `${month}-01` });
    return list;
  });
  const remove = (id: string) => setDraft((d) => (d ?? saved).filter((r) => r.id !== id));

  // Excel-style filters on every column of the report (on what the box shows).
  const show = (r: SlotRow, f: Field | "ground" | "before" | "late") => f === "ground" ? hms(r.ground_time) : f === "before" ? hm(r.arr_before)
    : f === "late" ? hm(r.late) : f === "date" ? dayShort(r.date) : r[f];
  const reportCols = useMemo<FilterColumn<SlotRow>[]>(() => [...FIELDS.filter((f) => f !== "note"), "ground", "before", "late"].map((k) =>
    ({ key: k, get: (r: SlotRow) => k === "ground" && r.note ? r.note : show(r, k as Field) })), []);
  const report = useColumnFilters(worked, reportCols);

  const turns = q.data?.dubai.turns ?? [];
  const dxbCols = useMemo<FilterColumn<Turn>[]>(() => [
    { key: "date", get: (t) => dayShort(t.date) }, { key: "local", get: (t) => dayShort(t.local_date) },
    { key: "flights", get: (t) => `${t.arr_flight} / ${t.dep_flight}` }, { key: "reg", get: (t) => t.reg },
    { key: "late", get: (t) => t.late_min ? hm(t.late_min) : "–" }, { key: "band", get: (t) => t.late_band ? BAND[t.late_band] : "–" },
    { key: "logged", get: (t) => t.in_flight_log ? (t.logged_band ? BAND[t.logged_band] : "–") : "" },
    { key: "longer", get: (t) => t.extended > 0 ? hm(t.extended) : "–" }, { key: "hours", get: (t) => String(t.grounded_hours || "–") },
    { key: "loggedh", get: (t) => t.in_flight_log ? String(t.logged_hours || "–") : "" },
    { key: "check", get: (t) => !t.problems?.length ? "Matches" : t.problems.some((p) => p.startsWith("not in")) ? "Not in the DXB flight log" : "Does not match" },
  ], []);
  const dxb = useColumnFilters(turns, dxbCols);

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  const issues = d?.dubai.issues ?? [];
  const totalAed = dxb.shown.reduce((t, { r }) => t + Number(r.expected_amount ?? 0), 0);
  const errFor = (i: number, f: string) => rowErrors.find((e) => e.index === i && e.field === f)?.message;
  const cell = (r: SlotRow, i: number, f: Field, cls = "") => editable
    ? <td className={cls}><input className={`slot-in ${TIMES.includes(f) ? "n" : ""}`} value={r[f]} style={{ width: WIDTH[f] ?? 52 }}
        maxLength={f === "note" ? 120 : f === "date" ? 10 : 12} aria-label={`${HEAD[f]}, ${r.flight || "row"} ${r.date}`}
        aria-invalid={errFor(i, f) ? true : undefined} title={errFor(i, f)} onChange={(e) => edit(r.id, f, e.target.value)} /></td>
    : <td className={`${TIMES.includes(f) ? "num" : ""} ${cls}`}>{f === "date" ? dayShort(r.date) : r[f]}</td>;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Main calculation</h1>
          <p className="muted" style={{ margin: 0 }}>Ground time and slot utilization (times in UTC), and the Dubai check of late arrival and extended ground time</p>
        </div>
        <div className="toolbar">
          <label className="sr-only" htmlFor="slot-month">Month</label>
          <input id="slot-month" type="month" className="fx-date" value={month} disabled={dirty}
                 title={dirty ? "Save or discard your changes first" : undefined} onChange={(e) => e.target.value && onMonth(e.target.value)} />
          {editable && <>
            <input ref={input} type="file" accept=".xlsx" hidden onChange={(e) => upload(e.target.files?.[0])} />
            <button className="btn" disabled={busy || dirty} onClick={() => input.current?.click()}>Upload Excel</button>
          </>}
          <button className="btn" disabled={!d?.rows.length || dirty} title={dirty ? "Save first: the export is of the saved month" : undefined}
                  onClick={() => saveBlob(`/focs/slot/${month}/excel`, `GROUND_TIME_SLOT_UTILIZATION_${month}.xlsx`).catch((e) => toast(`Export failed: ${e.message}`, "bad"))}>Export Excel</button>
          {editable && d?.rows.length ? <>
            <button className="btn btn-danger" disabled={busy || dirty} onClick={() => setClearing(true)}>Clear</button>
            {dirty && <button className="btn" disabled={busy} onClick={() => { setDraft(null); setRowErrors([]); setError(""); }}>Discard changes</button>}
            <button className="btn btn-primary" disabled={busy || !dirty} onClick={save}>{busy ? "Saving…" : "Save"}</button>
          </> : null}
        </div>
      </div>
      {error && <div className="notice notice-bad" role="alert">{error}{rowErrors.length > 0 && <> {rowErrors.slice(0, 3).map((e) => `Row ${e.index + 1}: ${e.message}`).join("; ")}</>}</div>}
      {!d ? <Loading label="Loading" /> : !d.rows.length ? (
        <div className="notice notice-info" role="status">
          No slot report for {monthName(month)} yet. {editable ? "Upload the month's GROUND TIME & SLOT UTILIZATION workbook." : ""}
        </div>
      ) : <>
        <p className="muted" role="status" style={{ margin: "0 0 10px" }}>
          <strong>{d.file_name}</strong>: {d.rows.length} sector(s){d.updated_at && <>, last saved {new Date(d.updated_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}{d.updated_by ? ` by ${d.updated_by}` : ""}</>}.
          {d.warnings.length > 0 && <> {d.warnings.join("; ")}.</>}
          {dirty && <strong className="status status-warn" style={{ marginLeft: 8 }}><span className="status-mark" aria-hidden="true" />Unsaved changes</strong>}
        </p>
        <div className="tabs" role="tablist" aria-label="Main calculation">
          <button role="tab" aria-selected={view === "report"} onClick={() => setView("report")}>Slot report <span className="count">{rows.length}</span></button>
          <button role="tab" aria-selected={view === "dxb"} onClick={() => setView("dxb")}>
            DXB: late arrival and extended ground time <span className="count">{issues.length}</span></button>
          <button role="tab" aria-selected={view === "log"} onClick={() => setView("log")}>Edit log</button>
        </div>

        {view === "report" && (
          <section className="panel" aria-label="Slot report">
            <div className="toolbar" style={{ margin: "8px 12px", justifyContent: "flex-start" }}>
              <span className="muted">{report.shown.length === rows.length ? `${rows.length} row(s)` : `${report.shown.length} of ${rows.length} row(s) shown`}</span>
              {report.active && <button className="btn-link" onClick={report.clear}>Clear filters</button>}
              {editable && <button className="btn" onClick={() => addAfter(null)}>Add row</button>}
              {editable && <span className="muted" style={{ fontSize: 13 }}>Type in any box, then Save. Times are HH:MM (UTC). Ground time and arrival columns work themselves out.</span>}
            </div>
            <div style={{ overflowX: "auto" }}>
              <table className="grid slot-table" aria-label="Ground time and slot utilization">
                <thead><tr>
                  {report.head("date", "DATE")}{report.head("flight", "FLT NO")}{report.head("from", "FROM")}{report.head("to", "TO")}
                  {report.head("std", "STD", "num")}{report.head("sta", "STA", "num")}{report.head("resched", "Resched.", "num slot-red")}
                  {report.head("reg", "A/C")}{report.head("dc", "DC", "num")}{report.head("out", "O", "num")}{report.head("off", "OFF", "num")}
                  {report.head("on", "ON", "num")}{report.head("in", "IN", "num")}{report.head("ground", "GROUND TIME", "num")}
                  {report.head("before", "Arrv BeFore", "num")}{report.head("late", "Late Arrival", "num")}{editable && <><th>Remark</th><th /></>}
                </tr></thead>
                <tbody>{report.shown.map(({ r, i }) => (
                  <tr key={r.id} className={r.to === "DXB" || r.from === "DXB" ? "slot-dxb" : undefined}>
                    {cell(r, i, "date", r.note ? "slot-note" : "")}{cell(r, i, "flight", r.note ? "slot-note" : "")}{cell(r, i, "from", r.note ? "slot-note" : "")}
                    {cell(r, i, "to")}{cell(r, i, "std")}{cell(r, i, "sta")}{cell(r, i, "resched", "slot-red")}{cell(r, i, "reg")}
                    {cell(r, i, "dc")}{cell(r, i, "out")}{cell(r, i, "off")}{cell(r, i, "on")}{cell(r, i, "in")}
                    {r.note ? <td colSpan={3} className="slot-note" style={{ textAlign: "center" }}>{r.note}</td>
                      : <><td className="num">{hms(r.ground_time)}</td><td className="num">{hm(r.arr_before)}</td><td className="num">{hm(r.late)}</td></>}
                    {editable && <td><input className="slot-in" value={r.note} maxLength={120} style={{ width: 150 }} placeholder="—"
                      aria-label={`Remark, ${r.flight} ${r.date}`} title="A remark (return to base, maintenance flight) replaces the ground time"
                      onChange={(e) => edit(r.id, "note", e.target.value)} /></td>}
                    {editable && <td style={{ whiteSpace: "nowrap" }}>
                      <button className="btn-link" title="Add a row below" aria-label={`Add a row below ${r.flight} ${r.date}`} onClick={() => addAfter(r.id)}>+</button>
                      <button className="btn-link" style={{ marginLeft: 8, color: "var(--bad)" }} aria-label={`Delete row ${r.flight} ${r.date}`} onClick={() => remove(r.id)}>Delete</button>
                    </td>}
                  </tr>))}</tbody>
              </table>
            </div>
          </section>
        )}

        {view === "dxb" && (
          <section className="panel" aria-label="Dubai check">
            <p className="muted" style={{ margin: "12px 16px" }}>
              dnata Annex B: <strong>1.13</strong> late arrival (on block against STA): 16–59 min 10%, 60–120 min 30%, 121–240 min 40%, 241 min or more 50% of the
              handling charge. <strong>1.14</strong> grounded one hour or more longer than the scheduled ground time (STD of the return leg − STA): 15% of the
              handling charge per hour, at most 3 hours, counted in whole hours. Checked against the DXB flight log (dnata's invoice as entered).
              {dirty && " Save your edits to check them here."}
              {!d.dubai.station && " No DXB station is set up, so nothing is checked against the flight log."}
            </p>
            <div className={`notice ${issues.length ? "notice-bad" : "notice-good"}`} role="status" style={{ margin: "0 16px 10px" }}>
              {turns.length} Dubai turnaround(s); {issues.length ? `${issues.length} do not match the DXB flight log.` : "all match the DXB flight log."}
              {" "}Expected surcharges{dxb.shown.length !== turns.length ? ` (${dxb.shown.length} shown)` : ""}: AED {money(totalAed.toFixed(2))}.
              {dxb.active && <> <button className="btn-link" onClick={dxb.clear}>Clear filters</button></>}
            </div>
            <div style={{ overflowX: "auto" }}>
              <table className="grid" aria-label="Dubai turnarounds">
                <thead>
                  <tr><th colSpan={4} /><th colSpan={5} className="num">1.13 Late arrival (ARR AFTER)</th><th colSpan={6} className="num">1.14 Extended ground time</th><th colSpan={2} /></tr>
                  <tr>{dxb.head("date", "Date (UTC)")}{dxb.head("local", "Dubai date")}{dxb.head("flights", "Flights")}{dxb.head("reg", "A/C")}
                    <th className="num tc-sub">STA</th><th className="num tc-sub">IN</th>{dxb.head("late", "late", "num")}{dxb.head("band", "expected", "num")}{dxb.head("logged", "logged", "num")}
                    <th className="num tc-sub">STD</th><th className="num tc-sub">O</th><th className="num tc-sub">sched. / actual</th>{dxb.head("longer", "longer by", "num")}
                    {dxb.head("hours", "expected h", "num")}{dxb.head("loggedh", "logged h", "num")}<th className="num">Expected AED</th>{dxb.head("check", "Check")}</tr>
                </thead>
                <tbody>{dxb.shown.map(({ r: t, i }) => {
                  const bandBad = t.in_flight_log && (t.late_band ?? "") !== (t.logged_band ?? "");
                  const hoursBad = t.in_flight_log && t.grounded_hours !== t.logged_hours;
                  return (
                    <tr key={i} data-testid="dxb-turn">
                      <td>{dayShort(t.date)}</td><td>{dayShort(t.local_date)}</td><td>{t.arr_flight} / {t.dep_flight}</td><td>{t.reg}</td>
                      <td className="num">{t.sta}</td><td className="num">{t.ata}</td><td className="num">{t.late_min ? hm(t.late_min) : "–"}</td>
                      <td className={`num ${bandBad ? "tc-bad" : ""}`}>{t.late_band ? BAND[t.late_band] : "–"}</td>
                      <td className={`num ${bandBad ? "tc-bad" : ""}`}>{t.in_flight_log ? (t.logged_band ? BAND[t.logged_band] : "–") : ""}</td>
                      <td className="num">{t.std}</td><td className="num">{t.atd}</td><td className="num">{hm(t.scheduled_gt)} / {hm(t.actual_gt)}</td>
                      <td className="num">{t.extended > 0 ? hm(t.extended) : "–"}</td>
                      <td className={`num ${hoursBad ? "tc-bad" : ""}`}>{t.grounded_hours || "–"}</td>
                      <td className={`num ${hoursBad ? "tc-bad" : ""}`}>{t.in_flight_log ? (t.logged_hours || "–") : ""}</td>
                      <td className="num">{t.expected_amount && Number(t.expected_amount) ? money(t.expected_amount) : "–"}</td>
                      <td className="wrap">{!t.problems?.length ? <span className="status status-good"><span className="status-mark" aria-hidden="true" />Matches</span>
                        : <>{t.problems.join("; ")}
                          {d.dubai.station && <> · <Link to={`/station/flight-log?station=${d.dubai.station.id}&date=${t.local_date}`}>Open</Link></>}</>}</td>
                    </tr>);
                })}</tbody>
              </table>
            </div>
          </section>
        )}

        {view === "log" && (
          <section className="panel" aria-label="Edit log">
            <h2 className="panel-title">Edit log, {monthName(month)}</h2>
            {log.isLoading ? <Loading label="Loading" /> : log.isError ? <ErrorState error={log.error} /> : !log.data?.length
              ? <p className="muted" style={{ margin: "0 16px 16px" }}>Nothing changed yet.</p> : (
              <table className="grid" aria-label="Edit log">
                <thead><tr><th>When</th><th>Who</th><th>Row</th><th>Box</th><th>From</th><th>To</th></tr></thead>
                <tbody>{log.data.map((e, n) => (
                  <tr key={n}><td style={{ whiteSpace: "nowrap" }}>{new Date(e.at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}</td>
                    <td>{e.by}</td>
                    <td>{e.action === "edited" ? e.row : e.action === "imported" ? "Uploaded" : e.action === "cleared" ? "Cleared" : e.action}</td>
                    <td>{e.field}</td><td>{e.from}</td><td>{e.to}</td></tr>))}</tbody>
              </table>
            )}
          </section>
        )}
      </>}
      {clearing && (
        <Dialog title={`Clear ${monthName(month)}?`} onClose={() => setClearing(false)}>
          <p style={{ marginTop: 0 }}>This removes the slot report of {monthName(month)}, with any edits. The edit log keeps a record. Upload it again to bring it back.</p>
          <div className="actions">
            <button className="btn" onClick={() => setClearing(false)}>Cancel</button>
            <button className="btn btn-primary" disabled={busy} onClick={clear}>Clear</button>
          </div>
        </Dialog>
      )}
    </>
  );
}

export { lastMonth };
