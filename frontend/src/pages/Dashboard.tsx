import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, money, saveBlob } from "../api";
import { ErrorState, Loading } from "../ui";
import { StatusChip, type Dispute } from "./Disputes";
import Globe3D from "./Globe3D";

/* The administrators' dashboard: the network on a globe, what is verified, what is disputed and recovered, and what
   needs doing (missing invoices, duplicates, expiring agreements and guarantees), with the month-end accruals. */

type Ref = { id: string; invoice_no: string; period_from: string; period_to: string };
type St = { id: string; code: string; name: string; invoices: number; verified: number; unverified: number; open_disputes: number;
  missing: number; duplicates: number; expiring: number; flights_this_month: number; level: string; kinds: { kind: string; agent: string }[] };
type Money = { currency: string; disputed: string; open: string; recovered: string; count: number; open_count: number };
type Data = {
  today: string;
  kpis: { invoices: number; verified: number; unverified: number; uploaded_this_month: number; verified_this_month: number;
    open_disputes: number; disputes_over_30_days: number; missing: number; duplicates: number; expiring: number; expired: number };
  money: Money[]; recovered_by_month: { month: string; amounts: { currency: string; amount: string }[] }[];
  stations: St[];
  missing: { station: { id: string; code: string }; kind: string; kind_label: string; agent: string; period_from: string; period_to: string;
    days_with_flights: number; days_late: number; partly: boolean }[];
  duplicates: { type: string; station: { id: string; code: string }; kind: string; kind_label: string; detail: string; uploads: Ref[] }[];
  expiries: { what: string; station: { id: string; code: string }; reference: string; until: string; days_left: number; expired: boolean; note: string }[];
  disputes: Dispute[]; by_month: { month: string; uploaded: number; verified: number }[];
};
type Accruals = { month: string; rows: { station: { id: string; code: string }; kind: string; kind_label: string; agent: string; currency: string;
  invoices: number; invoiced: string; days_not_invoiced: number; flights_not_invoiced: number; accrual: string; fully_invoiced: boolean }[];
  totals: { currency: string; accrual: string }[] };

const STILL = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (iso: string) => `${Number(iso.slice(8, 10))} ${MON[Number(iso.slice(5, 7)) - 1]}`;
const monthName = (ym: string) => `${MON[Number(ym.slice(5, 7)) - 1]} ${ym.slice(2, 4)}`;
const summaryLink = (sid: string, kind: string, from: string, to: string) => `/station/summary?station=${sid}&kind=${kind}&from=${from}&to=${to}`;

function useCount(target: number, ms = 1100) {
  const [v, setV] = useState(STILL ? target : 0);
  useEffect(() => {
    if (STILL) { setV(target); return; }
    let raf = 0; const t0 = performance.now();
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / ms);
      setV(target * (1 - Math.pow(1 - k, 3)));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return v;
}

function Num({ value, decimals = 0 }: { value: number; decimals?: number }) {
  const v = useCount(value);
  return <>{v.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}</>;
}

function Gauge({ done, total }: { done: number; total: number }) {
  const pct = total ? done / total : 0;
  const shown = useCount(pct * 100);
  const c = 2 * Math.PI * 52;
  return (
    <svg className="db-gauge" viewBox="0 0 128 128" role="img" aria-label={`${done} of ${total} invoices verified`}>
      <circle cx="64" cy="64" r="52" className="db-gauge-track" />
      <circle cx="64" cy="64" r="52" className="db-gauge-arc" strokeDasharray={`${c * shown / 100} ${c}`} transform="rotate(-90 64 64)" />
      <text x="64" y="62" textAnchor="middle" className="db-gauge-num">{Math.round(shown)}%</text>
      <text x="64" y="82" textAnchor="middle" className="db-gauge-sub">verified</text>
    </svg>);
}

function Tile({ label, value, tone, to, hint }: { label: string; value: number; tone: "red" | "amber" | "green" | "blue"; to?: string; hint?: string }) {
  const body = <><span className="db-tile-num"><Num value={value} /></span><span className="db-tile-label">{label}</span>{hint && <span className="db-tile-hint">{hint}</span>}</>;
  return to ? <a href={to} className={`db-tile db-${tone}`}>{body}</a> : <div className={`db-tile db-${tone}`}>{body}</div>;
}

function TiltCard({ s, onOpen }: { s: St; onOpen: () => void }) {
  const ref = useRef<HTMLButtonElement>(null);
  const [tilt, setTilt] = useState<CSSProperties>({});
  const pct = s.invoices ? s.verified / s.invoices : 0;
  return (
    <button ref={ref} className={`db-station db-l-${s.level}`} style={tilt} onClick={onOpen}
      onMouseMove={(e) => {
        if (STILL) return;
        const r = ref.current!.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        setTilt({ transform: `perspective(700px) rotateX(${-y * 10}deg) rotateY(${x * 12}deg) translateZ(6px)` });
      }}
      onMouseLeave={() => setTilt({})}>
      <span className="db-station-head"><span className="db-light" aria-hidden="true" /><strong>{s.code}</strong><span className="db-station-name">{s.name}</span></span>
      <span className="db-bar" aria-label={`${s.verified} of ${s.invoices} verified`}><span style={{ width: `${pct * 100}%` }} /></span>
      <span className="db-station-facts">
        <span><b>{s.verified}</b>/{s.invoices} verified</span>
        {s.open_disputes > 0 && <span className="db-f-amber">{s.open_disputes} dispute(s)</span>}
        {s.missing > 0 && <span className="db-f-red">{s.missing} missing</span>}
        {s.duplicates > 0 && <span className="db-f-red">{s.duplicates} duplicate(s)</span>}
        {s.expiring > 0 && <span className="db-f-amber">{s.expiring} expiring</span>}
      </span>
      <span className="db-station-agents">{s.kinds.map((k) => k.agent).join(" · ")}{s.flights_this_month ? ` · ${s.flights_this_month} flights this month` : ""}</span>
    </button>);
}

function MonthBars({ rows }: { rows: Data["by_month"] }) {
  const max = Math.max(1, ...rows.map((r) => r.uploaded));
  if (rows.length === 0) return <p className="muted">No invoices uploaded yet.</p>;
  return (
    <div className="db-bars" role="img" aria-label="Invoices uploaded and verified by month">
      {rows.map((r, i) => (
        <div key={r.month} className="db-bars-col" title={`${monthName(r.month)}: ${r.uploaded} uploaded, ${r.verified} verified`}>
          <div className="db-bars-stack" style={{ height: `${(r.uploaded / max) * 100}%`, animationDelay: `${i * 60}ms` }}>
            <div className="db-bars-ver" style={{ height: `${r.uploaded ? (r.verified / r.uploaded) * 100 : 0}%` }} />
          </div>
          <span className="db-bars-n">{r.uploaded}</span>
          <span className="db-bars-m">{monthName(r.month)}</span>
        </div>))}
    </div>);
}

function AccrualPanel() {
  const now = new Date();
  const prev = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const [month, setMonth] = useState(`${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, "0")}`);
  const q = useQuery({ queryKey: ["accruals", month], queryFn: () => api.get<Accruals>(`/controls/accruals?month=${month}`) });
  return (
    <section className="db-panel db-span-2" aria-labelledby="acc-h">
      <div className="db-panel-head">
        <h2 id="acc-h">Month-end accruals</h2>
        <div className="db-panel-tools">
          <label className="db-inline">Month <input type="month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} /></label>
          <button className="btn" onClick={() => saveBlob(`/controls/accruals.xlsx?month=${month}`, `Accruals_${month}.xlsx`)}>Export</button>
        </div>
      </div>
      <p className="muted db-note">The month's flights on days no uploaded invoice covers, priced at the agreement rates: what to accrue until the invoices come.</p>
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !q.data ? <Loading label="Working out the accruals" /> : <>
        <div className="db-acc-totals">{q.data.totals.length === 0 ? <span className="db-ok">Nothing to accrue: every flight of {monthName(q.data.month)} is invoiced.</span>
          : q.data.totals.map((t) => <span key={t.currency} className="db-acc-chip"><small>{t.currency}</small> <Num value={Number(t.accrual)} decimals={2} /></span>)}</div>
        <div className="table-wrap"><table className="grid db-table">
          <thead><tr><th>Station</th><th>Agent</th><th className="num">Invoices</th><th className="num">Invoiced</th><th className="num">Days not invoiced</th>
            <th className="num">Flights not invoiced</th><th className="num">Accrual</th></tr></thead>
          <tbody>{q.data.rows.map((r) => (
            <tr key={r.station.id + r.kind} className={r.fully_invoiced ? "" : "db-row-acc"}>
              <td><strong>{r.station.code}</strong> <span className="muted">{r.kind_label}</span></td><td>{r.agent}</td>
              <td className="num">{r.invoices}</td><td className="num">{r.currency} {money(r.invoiced)}</td>
              <td className="num">{r.days_not_invoiced}</td><td className="num">{r.flights_not_invoiced}</td>
              <td className="num"><strong>{r.fully_invoiced ? "–" : `${r.currency} ${money(r.accrual)}`}</strong></td></tr>))}
            {q.data.rows.length === 0 && <tr><td colSpan={7} className="muted">No flights in the flight log for {monthName(q.data.month)}.</td></tr>}</tbody>
        </table></div></>}
    </section>);
}

export default function Dashboard() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api.get<Data>("/dashboard"), refetchInterval: 120000 });
  const nav = useNavigate();
  const d = q.data;
  const openStation = useCallback((code: string) => {
    const s = d?.stations.find((x) => x.code === code);
    if (!s) return;
    const t = new Date();
    const from = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-01`;
    nav(summaryLink(s.id, s.kinds[0]?.kind ?? "GROUND_HANDLING", from, t.toISOString().slice(0, 10)));
  }, [d, nav]);
  const globe = useMemo(() => (d?.stations ?? []).map((s) => ({ code: s.code, level: s.level, invoices: s.invoices })), [d]);
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!d) return <Loading label="Loading the dashboard" />;
  const k = d.kpis;
  const attention = k.missing + k.duplicates + k.expired;
  return (
    <div className="db">
      <section className="db-hero" aria-labelledby="db-h">
        <div className="db-hero-text">
          <p className="db-kicker">Station invoices, {new Date(d.today + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })}</p>
          <h1 id="db-h">{attention ? <>{attention} thing{attention > 1 ? "s" : ""} need you today</> : <>All stations in order</>}</h1>
          <div className="db-hero-row">
            <Gauge done={k.verified} total={k.invoices} />
            <div className="db-hero-facts">
              <p><span className="db-big"><Num value={k.verified} /></span> of {k.invoices} invoices verified</p>
              <p><span className="db-big"><Num value={k.open_disputes} /></span> disputes still open{k.disputes_over_30_days ? `, ${k.disputes_over_30_days} over 30 days` : ""}</p>
            </div>
          </div>
          <div className="db-recovered" aria-label="Money recovered from the agents">
            <p className="db-kicker">Recovered from the agents</p>
            {d.money.length === 0 ? <p className="db-dim">No disputes yet. Dispute a line from any invoice reconciliation.</p> :
              <div className="db-rec-row">{d.money.map((m) => (
                <div key={m.currency} className="db-rec"><small>{m.currency}</small>
                  <span className="db-rec-num"><Num value={Number(m.recovered)} decimals={2} /></span>
                  <span className="db-dim">of {money(m.disputed)} disputed · {money(m.open)} open</span></div>))}</div>}
          </div>
        </div>
        <div className="db-hero-globe">
          <Globe3D stations={globe} onPick={openStation} />
          <ul className="db-legend" aria-label="Colours">
            <li><i className="db-l-red" />Missing, duplicate or expired</li><li><i className="db-l-amber" />To verify or disputed</li>
            <li><i className="db-l-green" />All verified</li><li><i className="db-l-grey" />No invoices yet</li></ul>
        </div>
      </section>

      <div className="db-tiles">
        <Tile label="Missing invoices" value={k.missing} tone={k.missing ? "red" : "green"} to="#db-missing" hint="10 days after the period" />
        <Tile label="Possible duplicates" value={k.duplicates} tone={k.duplicates ? "red" : "green"} to="#db-dup" />
        <Tile label="Agreements and guarantees ending" value={k.expiring} tone={k.expired ? "red" : k.expiring ? "amber" : "green"} to="#db-exp"
          hint={k.expired ? `${k.expired} already ended` : "within 60 days"} />
        <Tile label="Disputes over 30 days" value={k.disputes_over_30_days} tone={k.disputes_over_30_days ? "amber" : "green"} to="/disputes" />
        <Tile label="Uploaded this month" value={k.uploaded_this_month} tone="blue" />
        <Tile label="Verified this month" value={k.verified_this_month} tone="blue" to="/verified-invoices" />
      </div>

      <section className="db-panel" aria-labelledby="st-h">
        <div className="db-panel-head"><h2 id="st-h">Stations</h2><span className="muted">Open a station's reconciliation</span></div>
        <div className="db-stations">{d.stations.map((s) => <TiltCard key={s.id} s={s} onOpen={() => openStation(s.code)} />)}</div>
      </section>

      <div className="db-grid">
        <section className="db-panel" id="db-missing" aria-labelledby="mi-h">
          <div className="db-panel-head"><h2 id="mi-h">Missing invoices</h2><span className="db-count">{d.missing.length}</span></div>
          {d.missing.length === 0 ? <p className="db-ok">Every period with flights has its invoice.</p> : <ul className="db-list">
            {d.missing.map((m, i) => <li key={i}><Link to={summaryLink(m.station.id, m.kind, m.period_from, m.period_to)}>
              <strong>{m.station.code}</strong> {m.agent}, {day(m.period_from)} to {day(m.period_to)}</Link>
              <span className="db-dim">{m.partly ? "partly invoiced, " : ""}{m.days_with_flights} day(s) with flights · {m.days_late} day(s) late</span></li>)}</ul>}
        </section>
        <section className="db-panel" id="db-dup" aria-labelledby="du-h">
          <div className="db-panel-head"><h2 id="du-h">Possible duplicates</h2><span className="db-count">{d.duplicates.length}</span></div>
          {d.duplicates.length === 0 ? <p className="db-ok">No flight is billed twice.</p> : <ul className="db-list">
            {d.duplicates.map((x, i) => <li key={i}><span><strong>{x.station.code}</strong> {x.type}</span><span className="db-dim">{x.detail}</span>
              <span className="db-refs">{x.uploads.map((u) => <Link key={u.id} to={summaryLink(x.station.id, x.kind, u.period_from, u.period_to)}>{u.invoice_no}</Link>)}</span></li>)}</ul>}
        </section>
        <section className="db-panel" id="db-exp" aria-labelledby="ex-h">
          <div className="db-panel-head"><h2 id="ex-h">Agreements and bank guarantees</h2><span className="db-count">{d.expiries.length}</span></div>
          {d.expiries.length === 0 ? <p className="db-ok">Nothing ends in the next 60 days.</p> : <ul className="db-list">
            {d.expiries.map((x, i) => <li key={i} className={x.expired ? "db-li-red" : ""}><span><strong>{x.station.code}</strong> {x.what}, {x.reference}</span>
              <span className="db-dim">{x.expired ? `ended ${Math.abs(x.days_left)} day(s) ago` : `ends in ${x.days_left} day(s)`}, {day(x.until)} {x.until.slice(0, 4)}{x.note ? ` · ${x.note}` : ""}</span></li>)}</ul>}
          <p className="db-note muted">Set a guarantee's date under Administration, Contracts, Bank guarantee.</p>
        </section>
        <section className="db-panel" aria-labelledby="dp-h">
          <div className="db-panel-head"><h2 id="dp-h">Oldest open disputes</h2><Link to="/disputes">All disputes</Link></div>
          {d.disputes.length === 0 ? <p className="db-ok">No open disputes.</p> : <ul className="db-list">
            {d.disputes.map((x) => <li key={x.id}><span><strong>{x.station.code}</strong> {x.line}</span>
              <span className="db-dim">{x.invoice_no} · {x.currency} {money(x.amount)} · <StatusChip s={x.status} /> · {x.age_days} day(s)</span></li>)}</ul>}
        </section>
        <section className="db-panel db-span-2" aria-labelledby="bm-h">
          <div className="db-panel-head"><h2 id="bm-h">Invoices by month</h2><span className="db-key"><i className="db-k-up" />uploaded <i className="db-k-ver" />verified</span></div>
          <MonthBars rows={d.by_month} />
        </section>
        <AccrualPanel />
      </div>
    </div>);
}
