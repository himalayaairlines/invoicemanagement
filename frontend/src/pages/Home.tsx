import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import { QueryState, useMe } from "../ui";

type Day = { date: string; not_sent: number; waiting: number; returned: number };
type StationWork = {
  station: { id: string; code: string; name: string }; local_today: string; today_total: number; today_not_sent: number;
  not_sent: number; returned: number; waiting_for_manager: number; dates: Day[]; is_manager: boolean;
};
type CheckItem = { key: string; title: string; done: boolean; detail: string; link: string; action: string };
type HomeData = {
  role: string; first_name: string;
  flights?: StationWork[];
  summary?: { station: { id: string; code: string }; kind: string; kind_label: string; invoice_no: string; from: string; to: string;
    lines: number; difference: string | null; remarks?: string }[];
  transit?: { station: { id: string; code: string }; month: string; errors: number; days: number; invoice?: number }[];
  admin?: { checklist: CheckItem[]; done: number; total: number; rates_you_can_approve: number; failed_jobs: number };
};

const STEPS: { title: string; who: string; roles: string[] }[] = [
  { title: "Enter flights and the services each one received", who: "Station staff", roles: ["STATION_AGENT", "STATION_MANAGER"] },
  { title: "Verify which services were actually used; the station types the name of the person who verified", who: "Station verifier", roles: ["STATION_MANAGER"] },
  { title: "Fix each station's rates as per contract; the cost of every flight is worked out from them", who: "Contract team", roles: ["CONTRACT_TEAM"] },
];

function Task({ count, title, detail, to, action, tone = "normal" }: {
  count?: number; title: string; detail?: string; to: string; action: string; tone?: "normal" | "urgent" | "quiet";
}) {
  return (
    <li className={`task task-${tone}`}>
      {count !== undefined && <span className="task-count" aria-hidden="true">{count}</span>}
      <div className="task-text">
        <strong>{title}</strong>
        {detail && <span>{detail}</span>}
      </div>
      <Link className={tone === "urgent" ? "btn btn-primary" : "btn"} to={to}>{action}</Link>
    </li>
  );
}

const fmt = (iso: string) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

export default function Home() {
  const me = useMe();
  const q = useQuery({ queryKey: ["home"], queryFn: () => api.get<HomeData>("/home"), refetchInterval: 60_000 });
  return (
    <>
      <div className="page-head"><h1>Hello, {me.full_name.split(" ")[0]}</h1></div>
      <Process role={me.role} />
      <QueryState q={q} loading="Loading your work">
        {(d) => {
          const tasks = buildTasks(d);
          const setupFirst = !!d.admin && d.admin.done < d.admin.total;
          const attention = (
            <section className="panel" aria-labelledby="todo-h">
              <h2 id="todo-h" className="panel-title">What needs your attention</h2>
              {tasks.length === 0
                ? <p className="all-clear">{setupFirst ? "Nothing else. Finish setting up the system first." : "Nothing needs your attention right now."}</p>
                : <ul className="tasks">{tasks}</ul>}
            </section>
          );
          return (
            <div className="home-grid">
              {setupFirst ? <><Checklist admin={d.admin!} />{attention}</> : <>{attention}{d.admin && <Checklist admin={d.admin} />}</>}
              {d.flights && d.flights.some((s) => s.dates.length > 0) && (
                <section className="panel" aria-labelledby="days-h">
                  <h2 id="days-h" className="panel-title">Days with flight records not yet verified</h2>
                  <table className="grid" aria-label="Days with flight records not yet verified">
                    <thead><tr><th>Station</th><th>Day</th><th className="num">Not verified</th><th className="num">Waiting for manager</th><th className="num">Returned</th><th /></tr></thead>
                    <tbody>
                      {d.flights.flatMap((s) => s.dates.map((day) => (
                        <tr key={s.station.id + day.date}>
                          <td>{s.station.code}</td><td>{fmt(day.date)}</td>
                          <td className="num">{day.not_sent || ""}</td><td className="num">{day.waiting || ""}</td>
                          <td className="num">{day.returned ? <strong className="neg">{day.returned}</strong> : ""}</td>
                          <td><Link to={`/station/flight-log?station=${s.station.id}&date=${day.date}`}>{s.is_manager && day.waiting ? "Verify" : "Open"}</Link></td>
                        </tr>
                      )))}
                    </tbody>
                  </table>
                </section>
              )}
            </div>
          );
        }}
      </QueryState>
    </>
  );
}

function buildTasks(d: HomeData) {
  const t: JSX.Element[] = [];
  for (const s of d.flights ?? []) {
    const log = `/station/flight-log?station=${s.station.id}`;
    if (s.is_manager && s.waiting_for_manager)
      t.push(<Task key={s.station.id + "v"} tone="urgent" count={s.waiting_for_manager} to={`${log}&date=${s.dates.find((x) => x.waiting)?.date ?? s.local_today}`}
        title={`Flight record(s) at ${s.station.code} waiting for your verification`} detail="Check the services used on each flight, then verify." action="Verify now" />);
    if (s.returned)
      t.push(<Task key={s.station.id + "r"} tone="urgent" count={s.returned} to={`${log}&date=${s.dates.find((x) => x.returned)?.date ?? s.local_today}`}
        title={`Flight record(s) at ${s.station.code} returned for correction`} detail="The reason is shown on each record." action="Correct" />);
    if (s.today_total === 0)
      t.push(<Task key={s.station.id + "t"} to={`${log}&date=${s.local_today}`} title={`No flights entered yet for today at ${s.station.code}`}
        detail={`Today at the station is ${fmt(s.local_today)}.`} action="Enter today's flights" />);
    else if (s.today_not_sent)
      t.push(<Task key={s.station.id + "n"} count={s.today_not_sent} to={`${log}&date=${s.local_today}`}
        title={`Flight(s) for today at ${s.station.code} not verified yet`} action="Open today" />);
    if (s.not_sent)
      t.push(<Task key={s.station.id + "o"} count={s.not_sent} to={`${log}&date=${s.dates.find((x) => x.not_sent && x.date < s.local_today)?.date ?? s.local_today}`}
        title={`Older flight(s) at ${s.station.code} not verified yet`} detail="See the days listed below." action="Open" />);
  }
  for (const x of d.transit ?? []) {
    const month = new Date(x.month + "T00:00:00Z").toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
    t.push(<Task key={`tr${x.station.id}${x.month}`} tone="urgent" count={x.errors} to={`/station/transit-check?station=${x.station.id}&month=${x.month.slice(0, 7)}`}
      title={x.invoice ? `Transit, passenger and CAAB tax discrepancies at ${x.station.code} for ${month}`
        : `Transit and point-to-point passengers at ${x.station.code} do not match H9's reports for ${month}`}
      detail={[x.days ? `On ${x.days} day(s).` : "", x.invoice ? `${x.invoice} on the CAAB invoice.` : "", "Open ones are listed until resolved or accepted."].filter(Boolean).join(" ")}
      action="See the discrepancies" />);
  }
  for (const x of d.summary ?? []) {
    const dd = (iso: string) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
    t.push(<Task key={`sm${x.station.id}${x.kind}${x.invoice_no}${x.from}`} tone="urgent" count={x.lines}
      to={`/station/summary?station=${x.station.id}&kind=${x.kind}&from=${x.from}&to=${x.to}`}
      title={`${x.station.code} ${x.kind_label.toLowerCase()} ${x.invoice_no} does not match the flight log`}
      detail={`${dd(x.from)} to ${dd(x.to)}: ${x.lines} service line(s) differ${x.difference ? ` (difference ${Number(x.difference).toLocaleString("en-US", { minimumFractionDigits: 2 })})` : ""}.${x.remarks ? ` Remarks: ${x.remarks}` : " Not verified yet."}`}
      action="See the summary" />);
  }
  if (d.admin?.rates_you_can_approve) t.push(<Task key="ra" tone="urgent" count={d.admin.rates_you_can_approve} to="/admin/rates" title="Contract rate(s) entered by another administrator, waiting for your approval" detail="Check them against the signed agreement first." action="Review rates" />);
  if (d.admin?.failed_jobs) t.push(<Task key="fj" tone="urgent" count={d.admin.failed_jobs} to="/admin/jobs" title="Background job(s) failed" action="View and retry" />);
  return t;
}

function Process({ role }: { role: string }) {
  return (
    <ol className="process" aria-label="How flights and services are verified">
      {STEPS.map((s, i) => {
        const mine = s.roles.includes(role);
        return (
          <li key={i} className={mine ? "mine" : undefined} aria-current={mine ? "step" : undefined}>
            <span className="process-n">{i + 1}</span>
            <span><strong>{s.title}</strong><br /><span className="muted">{s.who}{mine ? " (you)" : ""}</span></span>
          </li>
        );
      })}
    </ol>
  );
}

function Checklist({ admin }: { admin: NonNullable<HomeData["admin"]> }) {
  return (
    <section className="panel" aria-labelledby="setup-h">
      <h2 id="setup-h" className="panel-title">Setting up the system: {admin.done} of {admin.total} done</h2>
      <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={admin.total} aria-valuenow={admin.done}
           aria-label="Setup progress"><span style={{ width: `${(100 * admin.done) / admin.total}%` }} /></div>
      <ol className="checklist">
        {admin.checklist.map((c) => (
          <li key={c.key} className={c.done ? "done" : undefined}>
            <span className="check" aria-hidden="true">{c.done ? "✓" : ""}</span>
            <div><strong>{c.title}</strong><span className="sr-only">{c.done ? " (done)" : " (to do)"}</span><br /><span className="muted">{c.detail}</span></div>
            <Link className="btn" to={c.link}>{c.action}</Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
