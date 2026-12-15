import { useState } from "react";
import { api } from "../api";
import { AuthScene, Field } from "../ui";

/** First run: create the first administrator with the one-time setup code. */
export default function Setup({ enabled, onDone }: { enabled: boolean; onDone: () => void }) {
  const [v, setV] = useState({ setup_code: "", full_name: "", username: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (v.password !== v.confirm) { setError("The two passwords are different."); return; }
    setBusy(true); setError("");
    try {
      await api.post("/auth/setup", { setup_code: v.setup_code.trim(), full_name: v.full_name, username: v.username.trim() || null,
                                      email: v.email.trim() || null, password: v.password });
      onDone();
    } catch (err) { setError((err as Error).message); setBusy(false); }
  };

  return (
    <div className="signin">
      <div className="signin-side">
        <AuthScene />
        <h1>Station service verification</h1>
        <p>Welcome. The system is new and has no users yet.</p>
        <p>Create the first administrator. You will then be guided through adding stations, contracts, rates and people.</p>
      </div>
      <div className="signin-form">
        {!enabled ? (
          <>
            <h2>Setup is not available here</h2>
            <p>This system has no users yet, but web setup is turned off. Ask IT to create the first administrator with
              <code> python -m app.cli create-admin</code>.</p>
          </>
        ) : (
          <form onSubmit={submit}>
            <h2>Create the first administrator</h2>
            <Field label="Setup code" hint="In setup-code.txt in the system folder. It works once.">
              {(p) => <input {...p} required autoComplete="off" value={v.setup_code} onChange={set("setup_code")} autoFocus />}
            </Field>
            <Field label="Your full name">{(p) => <input {...p} required value={v.full_name} onChange={set("full_name")} />}</Field>
            <Field label="Username" hint="What you will sign in with, for example Admin100.">
              {(p) => <input {...p} required autoComplete="username" autoCapitalize="off" spellCheck={false} value={v.username} onChange={set("username")} />}
            </Field>
            <Field label="Work email (optional)">{(p) => <input {...p} type="email" autoComplete="email" value={v.email} onChange={set("email")} />}</Field>
            <Field label="Password" hint="12 or more characters with a capital letter and a digit. A shorter one works once only: you will choose a new one straight after.">
              {(p) => <input {...p} type="password" required autoComplete="new-password" value={v.password} onChange={set("password")} />}
            </Field>
            <Field label="Password again" error={error}>
              {(p) => <input {...p} type="password" required autoComplete="new-password" value={v.confirm} onChange={set("confirm")} />}
            </Field>
            <button className="btn btn-primary" disabled={busy}>{busy ? "Creating…" : "Create administrator and sign in"}</button>
          </form>
        )}
      </div>
    </div>
  );
}
