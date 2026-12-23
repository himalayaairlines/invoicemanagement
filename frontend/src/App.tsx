import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { api, ApiError } from "./api";
import Admin from "./pages/Admin";
import Focs from "./pages/Focs";
import TransitCheck from "./pages/TransitCheck";
import StationSummary from "./pages/StationSummary";
import DiscrepancyRecord from "./pages/DiscrepancyRecord";
import VerifiedInvoices from "./pages/VerifiedInvoices";
import DisputesPage from "./pages/Disputes";
import { useRef } from "react";
import { useLocation } from "react-router-dom";
import { ChangePasswordDialog, ForcedPasswordChange } from "./pages/ChangePassword";
import Rates from "./pages/Rates";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Setup from "./pages/Setup";
import StationLog from "./pages/StationLog";
import type { Me } from "./types";
import { can, Denied, ErrorState, Loading, MeContext } from "./ui";

export const ROLE_LABEL: Record<string, string> = {
  STATION_AGENT: "Station agent", STATION_MANAGER: "Sector manager", CONTRACT_TEAM: "Contract team", HQ_REVIEWER: "HQ reviewer", APPROVER: "Approver", FINANCE: "Finance", ADMIN: "Administrator", FLIGHT_DISPATCH: "Flight dispatcher",
};

function Guard({ me, capability, children }: { me: Me; capability: string; children: JSX.Element }) {
  return can(me, capability) ? children : <Denied />;
}

export default function App() {
  const qc = useQueryClient();
  const meQ = useQuery({ queryKey: ["me"], queryFn: () => api.get<Me>("/auth/me"), retry: false, staleTime: 60_000 });
  const [changingPassword, setChangingPassword] = useState(false);

  useEffect(() => {
    const signedOut = () => qc.setQueryData(["me"], undefined), reset = () => { signedOut(); qc.invalidateQueries({ queryKey: ["me"] }); };
    window.addEventListener("afin:signed-out", reset);
    return () => window.removeEventListener("afin:signed-out", reset);
  }, [qc]);

  const signedOut = meQ.isError && (meQ.error as ApiError).status === 401;
  const config = useQuery({
    queryKey: ["auth-config"], enabled: signedOut,
    queryFn: () => api.get<{ demo_login_enabled: boolean; needs_setup: boolean; setup_enabled: boolean }>("/auth/config"),
  });
  if (meQ.isPending) return <Loading label="Checking your session" />;
  if (meQ.isError) {
    if (!signedOut) return <ErrorState error={meQ.error} onRetry={() => meQ.refetch()} />;
    if (config.isPending) return <Loading />;
    const done = () => { qc.clear(); meQ.refetch(); };
    if (config.data?.needs_setup && !config.data.demo_login_enabled) return <Setup enabled={config.data.setup_enabled} onDone={done} />;
    return <Login onSignedIn={done} />;
  }
  const me = meQ.data;
  if (me.must_change_password)
    return <ForcedPasswordChange name={me.full_name} onDone={() => { qc.clear(); meQ.refetch(); }}
                                 onSignOut={async () => { await api.post("/auth/logout"); qc.clear(); meQ.refetch(); }} />;
  const isStation = me.role === "STATION_AGENT" || me.role === "STATION_MANAGER";
  const signOut = async () => { await api.post("/auth/logout"); qc.clear(); meQ.refetch(); };

  return (
    <MeContext.Provider value={me}>
      <a className="skip" href="#main">Skip to content</a>
      <header className="topbar">
        <span className="brand">
          <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#f5b301" />
            <path d="M4 25 13 10l4.5 7 3.5-4.5L28 25z" fill="#0a1d38" />
            <path d="m13 10 2.6 4-2 1.2-1.6-1.6-1.7 1.9z" fill="#fff" />
          </svg>
          Station service verification
        </span>
        <nav aria-label="Main">
          {me.role !== "FLIGHT_DISPATCH" && <NavLink to="/" end>Home</NavLink>}
          {(isStation || can(me, "flight_log.return") || me.role === "ADMIN") && <NavLink to="/station/flight-log">Daily flight log</NavLink>}
          {can(me, "rates.view") && <NavLink to="/rates">Rates and costs</NavLink>}
          {can(me, "focs.view") && <NavLink to="/focs">FOCS</NavLink>}
          {can(me, "admin") && <ControlMenu />}
          {can(me, "admin") && <NavLink to="/admin">Administration</NavLink>}
        </nav>
        <div className="who">
          <span>{me.full_name}, {ROLE_LABEL[me.role]}{me.all_stations ? "" : ` (${me.stations.map((s) => s.code).join(", ") || "no station"})`}</span>
          <button onClick={() => setChangingPassword(true)}>Change password</button>
          <button onClick={signOut}>Sign out</button>
        </div>
      </header>
      {me.demo === "stack" && (
        <div className="banner" role="note">
          Demo system with invented sample data, for trying things out. Nothing here is real, and nothing you do here affects the real system.
        </div>
      )}
      {me.demo === "loaded" && (
        <div className="banner" role="note">
          Demo data is loaded for testing: invented stations, people and flights. An administrator removes it in one step
          under Administration, Background jobs, before real use.
        </div>
      )}
      {changingPassword && <ChangePasswordDialog onClose={() => setChangingPassword(false)} />}
      <main id="main">
        <Routes>
          <Route path="/" element={me.role === "FLIGHT_DISPATCH" ? <Navigate to="/focs" replace /> : <Home />} />
          <Route path="/station/flight-log" element={<Guard me={me} capability="flight_log.view"><StationLog /></Guard>} />
          <Route path="/rates/*" element={<Guard me={me} capability="rates.view"><Rates /></Guard>} />
          <Route path="/dashboard" element={<Navigate to="/discrepancy-record" replace />} />
          <Route path="/disputes" element={<Guard me={me} capability="admin"><DisputesPage /></Guard>} />
          <Route path="/verified-invoices" element={<Guard me={me} capability="admin"><VerifiedInvoices /></Guard>} />
          <Route path="/discrepancy-record" element={<Guard me={me} capability="admin"><DiscrepancyRecord /></Guard>} />
          <Route path="/station/summary" element={<Guard me={me} capability="admin"><StationSummary /></Guard>} />
          <Route path="/station/transit-check" element={<Guard me={me} capability="flight_log.view"><TransitCheck /></Guard>} />
          <Route path="/focs" element={<Guard me={me} capability="focs.view"><Focs /></Guard>} />
          <Route path="/admin/*" element={<Guard me={me} capability="admin"><Admin /></Guard>} />
          <Route path="*" element={<div className="state"><p className="state-title">Page not found</p><NavLink to="/">Go to your start page</NavLink></div>} />
        </Routes>
      </main>
    </MeContext.Provider>
  );
}


/** Discrepancy record, verified invoices and disputes, under one menu. */
function ControlMenu() {
  const ref = useRef<HTMLDetailsElement>(null);
  const loc = useLocation();
  const here = ["/discrepancy-record", "/verified-invoices", "/disputes"].some((p) => loc.pathname.startsWith(p));
  useEffect(() => { if (ref.current) ref.current.open = false; }, [loc.pathname]);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) ref.current.open = false; };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);
  return (
    <details ref={ref} className={`navmenu${here ? " is-here" : ""}`}>
      <summary>Invoice control</summary>
      <div className="navmenu-list">
        <NavLink to="/discrepancy-record">Discrepancy record and dashboard</NavLink>
        <NavLink to="/verified-invoices">Verified invoices</NavLink>
        <NavLink to="/disputes">Disputes and credit notes</NavLink>
      </div>
    </details>);
}
