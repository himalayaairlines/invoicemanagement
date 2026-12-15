import { useState } from "react";
import { api } from "../api";
import { AuthScene, Dialog, Field, useToast } from "../ui";

function PasswordForm({ onDone, submitLabel }: { onDone: () => void; submitLabel: string }) {
  const [v, setV] = useState({ current: "", next: "", again: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => setV({ ...v, [k]: e.target.value });
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (v.next !== v.again) { setError("The two new passwords are different."); return; }
    setBusy(true); setError("");
    try { await api.post("/auth/change-password", { current_password: v.current, new_password: v.next }); onDone(); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  };
  return (
    <form onSubmit={submit}>
      <Field label="Current password">{(p) => <input {...p} type="password" required autoComplete="current-password" value={v.current} onChange={set("current")} autoFocus />}</Field>
      <Field label="New password" hint="At least 12 characters, with a capital letter and a digit. Not a phone number or a name.">
        {(p) => <input {...p} type="password" required autoComplete="new-password" value={v.next} onChange={set("next")} />}
      </Field>
      <Field label="New password again" error={error}>{(p) => <input {...p} type="password" required autoComplete="new-password" value={v.again} onChange={set("again")} />}</Field>
      <button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : submitLabel}</button>
    </form>
  );
}

/** Shown instead of the application while the person still has a password someone else gave them. */
export function ForcedPasswordChange({ name, onDone, onSignOut }: { name: string; onDone: () => void; onSignOut: () => void }) {
  return (
    <div className="signin">
      <div className="signin-side">
        <AuthScene />
        <h1>Choose your own password</h1>
        <p>Hello {name}. You signed in with a temporary password. Choose your own before you continue.</p>
        <p>Nobody else, including the administrator, will know it.</p>
      </div>
      <div className="signin-form">
        <h2>New password</h2>
        <PasswordForm onDone={onDone} submitLabel="Save and continue" />
        <p style={{ marginTop: 16 }}><button className="btn-link" onClick={onSignOut}>Sign out instead</button></p>
      </div>
    </div>
  );
}

export function ChangePasswordDialog({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  return (
    <Dialog title="Change your password" onClose={onClose}>
      <PasswordForm submitLabel="Change password" onDone={() => { toast("Password changed."); onClose(); }} />
    </Dialog>
  );
}
