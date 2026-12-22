/* First run: the interview records five principles and three goals. The contradiction detector
   needs them before anything else makes sense (design document, sections 11.5 and 17.1). */
import { useState } from "react";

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
  const [step, setStep] = useState(-1);       // -1: token, then 0..4 principles, then 5..7 goals
  const [answers, setAnswers] = useState({});
  const [saving, setSaving] = useState(false);

  const save = async () => {
    setSaving(true);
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
    setSaving(false);
    onDone();
  };

  if (step === -1) {
    return (
      <div className="interview">
        <h1>Before we start</h1>
        <p>The desktop app needs this device's token. The CLI printed it when the vault was created
          (<code>scripts/jarvis devices</code>). It stays on this machine.</p>
        <input placeholder="device token" defaultValue={localStorage.getItem("jarvis.token") ?? ""}
               onChange={(e) => localStorage.setItem("jarvis.token", e.target.value)} />
        <footer>
          <button onClick={() => setStep(0)}>Next</button>
          <button className="ghost" onClick={onDone}>Skip the interview</button>
        </footer>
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
