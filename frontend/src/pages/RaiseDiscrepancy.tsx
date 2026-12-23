import { useMemo, useState } from "react";
import { ApiError, api, money } from "../api";
import { Dialog, useMe, useToast } from "../ui";

/* Raise a discrepancy with the agent on an uploaded invoice: choose the lines, get an e-mail ready to copy, and keep it
   in the discrepancy record (one row, with a dispute on each line, which the row then follows). Nothing is sent. */

type Side = { qty: string; rate: string; amount: string } | null;
export type RaiseLineIn = { key: string; description: string; type: string; system: Side; uploaded: Side;
  difference: { qty: string; amount: string } | null; reason: string; explanation: string | null };
type Upload = { id: string; invoice_no: string; file_name: string; period_from: string; period_to: string };

const n = (v: string | null | undefined) => (v ? Number(v) : 0);
const day = (iso: string) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
const label = (l: RaiseLineIn) => `${l.description}${l.type ? ` (${l.type})` : ""}`;

export function composeMail(o: { to: string; station: string; upload: Upload; currency: string; sender: string;
  rows: { l: RaiseLineIn; amount: number; note: string }[] }) {
  const inv = o.upload.invoice_no || o.upload.file_name;
  const total = o.rows.reduce((a, r) => a + r.amount, 0);
  const subject = `Invoice ${inv} (${day(o.upload.period_from)} to ${day(o.upload.period_to)}): discrepancy, Himalaya Airlines ${o.station}`;
  const items = o.rows.map((r, i) => {
    const billed = r.l.uploaded ? `billed ${r.l.uploaded.qty} x ${money(r.l.uploaded.rate.split("/")[0])} = ${money(r.l.uploaded.amount)}` : "billed";
    const ours = r.l.system ? `our records show ${r.l.system.qty} (${money(r.l.system.amount)})` : "our records show none";
    return `${i + 1}. ${label(r.l)}: ${billed}; ${ours}. Amount in dispute: ${o.currency} ${money(r.amount.toFixed(2))}.${r.note ? `\n   ${r.note}` : ""}`;
  }).join("\n");
  const body = `Dear ${o.to} team,

We have checked your invoice ${inv} for ${o.station}, covering ${day(o.upload.period_from)} to ${day(o.upload.period_to)}, against our flight records and the agreed rates, and found the following differences:

${items}

Total in dispute: ${o.currency} ${money(total.toFixed(2))}.

Please review these items and issue a credit note for them, or send us the signed service records that support them.

Best regards,
${o.sender}
Himalaya Airlines`;
  return { subject, body, total };
}

export function CopyButton({ text, label: lab = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return <button type="button" className="btn" onClick={async () => {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      document.execCommand("copy"); t.remove();
    }
    setDone(true); setTimeout(() => setDone(false), 1800);
  }}>{done ? "Copied" : lab}</button>;
}

export function EmailView({ text, onClose }: { text: string; onClose: () => void }) {
  return (
    <Dialog title="E-mail raised with the agent" onClose={onClose} wide>
      <pre className="rd-mail">{text}</pre>
      <div className="actions"><CopyButton text={text} label="Copy e-mail" /><button className="btn" onClick={onClose}>Close</button></div>
    </Dialog>);
}

export default function RaiseDiscrepancy({ upload, lines, station, raiseTo, currency, path, onClose, onDone }: {
  upload: Upload; lines: RaiseLineIn[]; station: string; raiseTo: string; currency: string; path: string;
  onClose: () => void; onDone: () => void;
}) {
  const me = useMe();
  const toast = useToast();
  const [to, setTo] = useState(raiseTo);
  const [pick, setPick] = useState<Record<string, { on: boolean; amount: string }>>(() =>
    Object.fromEntries(lines.map((l) => [l.key, { on: n(l.difference?.amount) > 0, amount: n(l.difference?.amount) > 0 ? n(l.difference?.amount).toFixed(2) : "" }])));
  const [edited, setEdited] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const rows = lines.filter((l) => pick[l.key]?.on && n(pick[l.key].amount) > 0)
    .map((l) => ({ l, amount: n(pick[l.key].amount), note: (l.explanation || "").trim() }));
  const mail = useMemo(() => composeMail({ to, station, upload, currency, sender: me.full_name, rows }),
    [to, station, upload, currency, me.full_name, rows.map((r) => r.l.key + r.amount + r.note).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  const text = edited ?? `Subject: ${mail.subject}\n\n${mail.body}`;
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      await api.post(path, { raised_to: to, mail_text: text, mailed: true,
        lines: rows.map((r) => ({ line: label(r.l), amount: r.amount.toFixed(2), reason: r.l.uploaded && r.l.system ? "" : (r.l.reason || "").slice(0, 1000) })) });
      toast(`Discrepancy raised with ${to} and added to the discrepancy record.`);
      onDone(); onClose();
    } catch (x) { setErr((x as ApiError).message); } finally { setBusy(false); }
  };
  return (
    <Dialog title={`Raise a discrepancy on ${upload.invoice_no || upload.file_name}`} onClose={onClose} wide>
      <div className="rd-grid">
        <div>
          <label className="rd-to">Raised to <input value={to} maxLength={80} onChange={(e) => { setTo(e.target.value); setEdited(null); }} /></label>
          <p className="muted rd-hint">Tick the lines to raise. The amount is how much the invoice is above the flight log; change it if you claim less.</p>
          <div className="rd-lines">
            {lines.length === 0 && <p className="muted">No line differs from the flight log.</p>}
            {lines.map((l) => {
              const p = pick[l.key];
              return (
                <label key={l.key} className={`rd-line${p.on ? " is-on" : ""}`}>
                  <input type="checkbox" checked={p.on} onChange={(e) => { setPick({ ...pick, [l.key]: { ...p, on: e.target.checked } }); setEdited(null); }} />
                  <span className="rd-line-name">{label(l)}<small>invoice {l.uploaded ? `${l.uploaded.qty} · ${money(l.uploaded.amount)}` : "–"}, flight log {l.system ? `${l.system.qty} · ${money(l.system.amount)}` : "none"}</small></span>
                  <span className="rd-amt">{currency} <input inputMode="decimal" value={p.amount} aria-label={`Amount for ${label(l)}`}
                    onChange={(e) => { setPick({ ...pick, [l.key]: { on: true, amount: e.target.value } }); setEdited(null); }} /></span>
                </label>);
            })}
          </div>
          <p className="rd-total">In dispute: <strong>{currency} {money(mail.total.toFixed(2))}</strong> on {rows.length} line(s)</p>
        </div>
        <div>
          <div className="rd-mail-head"><strong>E-mail to copy</strong>{edited !== null && <button type="button" className="btn-link" onClick={() => setEdited(null)}>Write it again from the lines</button>}</div>
          <textarea className="rd-mail-edit" value={text} onChange={(e) => setEdited(e.target.value)} aria-label="E-mail to the agent" />
          <div className="actions" style={{ justifyContent: "flex-start" }}><CopyButton text={text} label="Copy e-mail" />
            <CopyButton text={mail.subject} label="Copy subject only" /></div>
          <p className="muted rd-hint">Nothing is sent from here: copy it into your e-mail. The e-mail is kept with the discrepancy record.</p>
        </div>
      </div>
      {err && <p className="field-error" role="alert">{err}</p>}
      <div className="actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-danger-solid" disabled={busy || rows.length === 0 || !to.trim()} onClick={submit}>Raise and add to the discrepancy record</button>
      </div>
    </Dialog>);
}
