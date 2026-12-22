/* First run: the interview records five principles and three goals. The contradiction detector
   needs them before anything else makes sense (design document, sections 11.5 and 17.1). */
import { useEffect, useState } from "react";

const PRINCIPLES = [
  { kind: "principle", ask: "What must JARVIS always do, whatever else happens?" },
  { kind: "negation", ask: "What must JARVIS never do?" },
  { kind: "principle", ask: "When two good options are equal, what should decide?" },
  { kind: "negation", ask: "What should never leave this house?" },
  { kind: "principle", ask: "What does 'good enough' mean in your work?" },
];
const GOALS = [
  { domain: "professional", ask: "What should be true at work by January 31?", target_date: "2027-01-31" },
  { domain: "professional", ask: "What are you building right now?", cadence_days: 7 },
  { domain: "personal", ask: "What should stay strong at home?", cadence_days: 7 },
];

export default function Interview({ onDone }) {
  const [step, setStep] = useState(-1);       // -1: connect, then 0..4 principles, then 5..7 goals
  const [answers, setAnswers] = useState({});
  const [saving, setSaving] = useState(false);
  const [vault, setVault] = useState(null);   // {exists, unlocked}, once known
  const [secret, setSecret] = useState("");   // the master key or the recovery code
  const [code, setCode] = useState("");       // the recovery code of a brand-new vault
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (step === -1 && vault === null) {
      fetch("/v1/memory/vault").then((r) => r.json()).then(setVault).catch(() => setVault({ error: true }));
    }
  }, [step, vault]);

  const create = async () => {
    setError("");
    try {
    const r = await fetch("/v1/memory/vault/unlock", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ create: true, device_name: "desktop app" }) });
    const out = await r.json().catch(() => ({ error: { message: "The gateway did not answer properly." } }));
    if (out.error) { setError(out.error.message); return; }
    localStorage.setItem("jarvis.token", out.token);   // this device's own token, on this machine only
    setCode(out.recovery_code);
    } catch (e) { setError(String(e)); }
  };

  const pair = async () => {
    setError("");
    const text = secret.trim();
    const isKey = /^[0-9a-fA-F]{64}$/.test(text);
    const r = await fetch("/v1/memory/vault/unlock", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...(isKey ? { key: text } : { recovery_code: text }), device_name: "desktop app" }) });
    const out = await r.json().catch(() => ({ error: { message: "The gateway did not answer properly." } }));
    if (out.error) { setError(out.error.message); return; }
    localStorage.setItem("jarvis.token", out.token);   // a fresh token for this device
    setStep(0);
  };

  const save = async () => {
    setSaving(true);
    try {
    const token = localStorage.getItem("jarvis.token") ?? "";
    const headers = { "Content-Type": "application/json", Authorization: `Bearer ${token}` };
    for (const [i, p] of PRINCIPLES.entries()) {
      const statement = (answers[i] ?? "").trim();
      if (statement) {
        await fetch("/v1/memory/principles", { method: "POST", headers, body: JSON.stringify({
          statement, kind: p.kind, domain: "mixed", rationale: `The interview, ${new Date().toLocaleDateString()}` }) });
      }
    }
    for (const [i, g] of GOALS.entries()) {
      const title = (answers[5 + i] ?? "").trim();
      if (title) {
        await fetch("/v1/memory/goals", { method: "POST", headers, body: JSON.stringify({
          title, domain: g.domain, cadence_days: g.cadence_days ?? 7, target_date: g.target_date ?? null }) });
      }
    }
    } catch (e) { console.error(e); } finally {
      setSaving(false);
      onDone();                 // always remember: the interview must never come back unasked
    }
  };

  if (step === -1) {
    if (code) {
      const last = code.split("-").pop();
      return (
        <div className="interview">
          <h1>Your recovery code</h1>
          <p>Write it on paper now. It is shown only this once, and without it a backup cannot be
            opened on another computer.</p>
          <pre style={{ fontSize: 18, letterSpacing: 1 }}>{code}</pre>
          <input placeholder={`type the last 7 characters (${last})`} value={confirm}
                 onChange={(e) => setConfirm(e.target.value)} />
          <footer>
            <button disabled={confirm.trim().toUpperCase() !== last} onClick={() => setStep(0)}>I wrote it down</button>
          </footer>
        </div>
      );
    }
    return (
      <div className="interview">
        <h1>Before we start</h1>
        <p style={{ opacity: 0.7 }}>These five principles and three goals are optional — answer any,
          or none. You can change them later; JARVIS will not ask again.</p>
        {!vault ? <p>Looking for the memory...</p> : vault.exists ? (
          <>
            <p>This memory already exists. Give JARVIS the master key or the recovery code and this
              app gets a token of its own — it stays on this machine.</p>
            <input placeholder="master key (64 hex) or recovery code" value={secret}
                   onChange={(e) => setSecret(e.target.value)} />
            <p>Or paste the token the CLI kept in <code>data/cli/token</code>:</p>
            <input placeholder="device token" defaultValue={localStorage.getItem("jarvis.token") ?? ""}
                   onChange={(e) => localStorage.setItem("jarvis.token", e.target.value)} />
            {error && <p style={{ color: "#f87171" }}>{error}</p>}
            <footer>
              <button onClick={secret.trim() ? pair : () => setStep(0)}>Next</button>
              <button className="ghost" onClick={onDone}>Skip for now (all optional)</button>
            </footer>
          </>
        ) : (
          <>
            <p>There is no memory yet on this machine. JARVIS will make an encrypted one and give
              this app its own token.</p>
            {error && <p style={{ color: "#f87171" }}>{error}</p>}
            <footer>
              <button onClick={create}>Create the encrypted memory</button>
              <button className="ghost" onClick={onDone}>Skip for now (all optional)</button>
            </footer>
          </>
        )}
      </div>
    );
  }

  const principle = step < 5;
  const item = principle ? PRINCIPLES[step] : GOALS[step - 5];
  const last = step === 7;
  return (
    <div className="interview">
      <h1>{principle ? `Principle ${step + 1} of 5` : `Goal ${step - 4} of 3`}</h1>
      <p className="ask">{item.ask}</p>
      <textarea autoFocus value={answers[step] ?? ""} rows={3}
                onChange={(e) => setAnswers({ ...answers, [step]: e.target.value })} />
      <footer>
        {step > 0 && <button className="ghost" onClick={() => setStep(step - 1)}>Back</button>}
        <button disabled={saving} onClick={() => (last ? save() : setStep(step + 1))}>
          {last ? (saving ? "Saving…" : "Finish") : "Next"}
        </button>
      </footer>
    </div>
  );
}
