import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { AuthScene, Field } from "../ui";

type DemoUser = { id: string; full_name: string; role: string; stations: string };

export default function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const config = useQuery({ queryKey: ["auth-config"], queryFn: () => api.get<{ demo_login_enabled: boolean; demo_mode: string | null }>("/auth/config") });
  const demo = useQuery({
    queryKey: ["demo-users"], queryFn: () => api.get<DemoUser[]>("/auth/demo-users"), enabled: config.data?.demo_login_enabled === true,
  });

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError("");
    try { await fn(); onSignedIn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="signin">
      <div className="signin-side">
        <AuthScene />
        <h1>Station service verification</h1>
        <p>Daily flight logs from stations, the check of the services actually used, and their cost as per contract.</p>
      </div>
      <div className="signin-form">
        <form onSubmit={(e) => { e.preventDefault(); run(() => api.post("/auth/login", { email, password })); }}>
          <h2>Sign in</h2>
          <Field label="Username or email">
            {(p) => <input {...p} type="text" autoComplete="username" autoCapitalize="off" spellCheck={false} required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />}
          </Field>
          <Field label="Password" error={error}>
            {(p) => <input {...p} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
          <button className="btn btn-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          <p className="muted" style={{ marginTop: 12 }}>Forgotten your password, or need an account? Your system administrator sets them up.</p>
        </form>
        {demo.data && (
          <section aria-labelledby="demo-h" style={{ marginTop: 20 }}>
            <h2 id="demo-h">Demo sign-in</h2>
            <p className="muted">{config.data?.demo_mode === "loaded"
              ? "Demo data is loaded for testing. Pick an invented person to try the system through their eyes. Administrators sign in with their own account above."
              : "This is the demo system with invented data. Pick a person to see the system through their eyes."}</p>
            <ul className="demo-list">
              {demo.data.map((u) => (
                <li key={u.id}>
                  <button className="btn" disabled={busy} onClick={() => run(() => api.post("/auth/demo-login", { user_id: u.id }))}>
                    <span>{u.full_name}</span><span className="muted">{u.role === "STATION_MANAGER" ? "sector manager" : u.role.replace("_", " ").toLowerCase()}, {u.stations}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
