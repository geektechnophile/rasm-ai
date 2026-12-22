/* The dashboard shell (design document, section 11.5): chat, proposals, goals and scoreboard,
   principles, the Morning Whisper, the run log with undo, devices, and the pause switch. */
import { useEffect, useState } from "react";

function Proposals({ token, jarvis }) {
  const [rows, setRows] = useState([]);
  const load = () =>
    fetch("/v1/agent/proposals?state=pending", { headers: { Authorization: `Bearer ${token()}` } })
      .then((r) => (r.ok ? r.json() : [])).then(setRows);
  useEffect(load, []);
  const decide = (id, decision) =>
    fetch(`/v1/agent/proposals/${id}/decide`, {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token()}` },
      body: JSON.stringify({ decision }),
    }).then((r) => r.json()).then((out) => {
      load();
      if (out.executed?.run_id) jarvis.pendingUndo = out.executed.run_id;
    });
  return (
    <div className="proposals">
      {rows.length === 0 && <p className="empty">Nothing waiting. The agent proposes; you decide (section 8.1).</p>}
      {rows.map((p) => (
        <div className="row" key={p.id}>
          <span><b>{p.action}</b> — {p.reason}</span>
          <em>{new Date(p.created_at).toLocaleDateString()}</em>
          <button onClick={() => decide(p.id, "approve")}>accept</button>
          <button onClick={() => decide(p.id, "reject")}>reject</button>
        </div>
      ))}
    </div>
  );
}

function Runs({ token, jarvis }) {
  const [rows, setRows] = useState([]);
  const load = () =>
    fetch("/v1/agent/runs?limit=20", { headers: { Authorization: `Bearer ${token()}` } })
      .then((r) => (r.ok ? r.json() : [])).then(setRows);
  useEffect(load, []);
  const undo = (id) =>
    fetch(`/v1/agent/runs/${id}/undo`, {
      method: "POST", headers: { Authorization: `Bearer ${token()}` },
    }).then(load);
  return (
    <div className="runs">
      {rows.length === 0 && <p className="empty">No runs yet. Every run lists its calls and how to reverse them.</p>}
      {rows.map((r) => (
        <div className="row" key={r.id}>
          <span>{r.goal.slice(0, 44)} <em>{r.stop_reason ?? ""}</em></span>
          <button onClick={() => undo(r.id)} disabled={!r.tool_calls?.some((c) => c.state === "done" && c.undo)}>undo</button>
        </div>
      ))}
    </div>
  );
}

function Whisper({ token, jarvis }) {
  const [briefing, setBriefing] = useState(null);
  const load = () =>
    fetch("/v1/memory/briefing", { headers: { Authorization: `Bearer ${token()}` } })
      .then((r) => (r.ok ? r.json() : null)).then(setBriefing);
  useEffect(load, []);
  return (
    <div className="whisper">
      {briefing ? (
        <>
          <p>{briefing.text}</p>
          <p className="empty">{briefing.quality} · {briefing.audio_ms ? (briefing.audio_ms / 1000).toFixed(0) + " s" : "not spoken yet"} · {briefing.day}</p>
          <button onClick={() => jarvis.speak?.(briefing.text)}>play</button>
        </>
      ) : <p className="empty">The Morning Whisper is written by the night run (section 8.6).</p>}
    </div>
  );
}

function Scoreboard({ token }) {
  const [board, setBoard] = useState(null);
  const [needsMe, setNeedsMe] = useState([]);
  const load = () => {
    const call = (path) => fetch(path, { headers: { Authorization: `Bearer ${token()}` } }).then((r) => (r.ok ? r.json() : null));
    call("/v1/memory/scoreboard").then(setBoard);
    call("/v1/memory/progress?confirm=false").then((rows) => setNeedsMe(rows ?? []));
  };
  useEffect(load, []);
  const confirm = (id, accept) =>
    fetch(`/v1/memory/progress/${id}/confirm`, {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token()}` },
      body: JSON.stringify({ accept }),
    }).then(load);
  return (
    <div className="scoreboard">
      <div className="states">
        {["seed", "active", "shipped", "stalled"].map((k) => <span key={k}>{k}: <b>{board?.pipeline[k] ?? 0}</b></span>)}
        {Object.entries(board?.wins ?? {}).map(([domain, n]) => <span key={domain}>{domain}: <b>{n}</b> win{n === 1 ? "" : "s"}</span>)}
      </div>
      {board?.conflicts.map((c) => <p key={c.id} className="conflict">{c.rule}: {c.explanation}</p>)}
      {needsMe.length > 0 && <h4>is this right?</h4>}
      {needsMe.map((r) => (
        <p key={r.id}>{r.kind} — “{r.text}” <button onClick={() => confirm(r.id, true)}>yes</button>
          <button onClick={() => confirm(r.id, false)}>no</button></p>
      ))}
    </div>
  );
}

const PERSONAS = [
  ["jarvis", "JARVIS"], ["architect", "Architect"], ["skeptic", "Skeptic"],
  ["lateral", "Lateral"], ["deadpool", "Deadpool"], ["boardroom", "Boardroom"],
];

export default function Dashboard({ jarvis }) {
  const [persona, setPersona] = useState("jarvis");
  const [draft, setDraft] = useState("");
  const [goals, setGoals] = useState([]);
  const [principles, setPrinciples] = useState([]);
  const [tab, setTab] = useState("goals");
  const token = () => localStorage.getItem("jarvis.token") ?? "";

  useEffect(() => {
    const load = async (path, set) => {
      try {
        const r = await fetch(`/v1/memory/${path}`, { headers: { Authorization: `Bearer ${token()}` } });
        if (r.ok) set(await r.json());
      } catch { /* the stack may not be up yet; the panels just stay empty */ }
    };
    load("goals", setGoals);
    load("principles", setPrinciples);
  }, []);

  const send = () => {
    const text = draft.trim();
    if (!text || jarvis.busy || jarvis.paused) return;
    setDraft("");
    jarvis.send(text, { persona });
  };

  return (
    <div className="dashboard">
      <section className="chat">
        <header>
          <div className="personas">
            {PERSONAS.map(([id, label]) => (
              <button key={id} className={persona === id ? "on" : ""} onClick={() => setPersona(id)}>{label}</button>
            ))}
          </div>
          <div className="voice-controls">
            <button className={jarvis.speakerOn ? "on" : ""} title="speaker"
                    onClick={() => jarvis.setSpeakerOn(!jarvis.speakerOn)}>speaker</button>
            <button className={`mic ${jarvis.micOn ? "on" : ""}`} title="hold to talk"
                    onMouseDown={() => jarvis.pushToTalk(true)}
                    onMouseUp={() => jarvis.pushToTalk(false)}
                    onMouseLeave={() => jarvis.micOn && jarvis.pushToTalk(false)}>
              {jarvis.micOn ? "listening…" : "hold to talk"}
            </button>
            <label className="pause">
              <input type="checkbox" checked={jarvis.paused} onChange={(e) => jarvis.setPaused(e.target.checked)} />
              paused
            </label>
          </div>
        </header>
        <div className="messages">
          {jarvis.messages.map((m, i) => (
            <div key={i} className={`message ${m.role}`}>
              {m.mood && <span className="mood">{m.mood}</span>}
              <p>{m.text}</p>
            </div>
          ))}
          {jarvis.busy && <div className="message assistant"><p>…</p></div>}
        </div>
        <footer>
          <input value={draft} placeholder={jarvis.paused ? "paused" : "Say something…"}
                 onChange={(e) => setDraft(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && send()} />
          <button onClick={send} disabled={jarvis.busy || jarvis.paused}>Send</button>
          <button className={`mic ${jarvis.micOn ? "on" : ""}`} title="hold to talk"
                  onMouseDown={() => jarvis.pushToTalk(true)}
                  onMouseUp={() => jarvis.pushToTalk(false)}
                  onMouseLeave={() => jarvis.micOn && jarvis.pushToTalk(false)}>mic</button>
        </footer>
      </section>

      <aside className="panels">
        <nav>
          {["goals", "principles", "proposals", "whisper", "runlog", "devices"].map((id) => (
            <button key={id} title={id} aria-label={id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}>
              {{ goals: "🎯", principles: "⚖️", proposals: "✅", whisper: "🌙", runlog: "🧩", devices: "📱" }[id] ?? "•"}
            </button>
          ))}
        </nav>

        {tab === "goals" && (
          <div className="panel">
            <h2>Goals & scoreboard</h2>
            <Scoreboard token={token} />
            {goals.map((g) => (
              <div key={g.id} className="row">
                <span>{g.title}</span>
                <em>{g.status}</em>
                <button onClick={async () => {
                  await fetch(`/v1/memory/goals/${g.id}`, { method: "PATCH", headers: {
                    "Content-Type": "application/json", Authorization: `Bearer ${token()}` },
                    body: JSON.stringify({ status: "done" }) });
                  setGoals((all) => all.map((x) => (x.id === g.id ? { ...x, status: "done" } : x)));
                }}>win</button>
              </div>
            ))}
            {goals.length === 0 && <p className="empty">The interview records goals here.</p>}
          </div>
        )}

        {tab === "principles" && (
          <div className="panel">
            <h2>My principles</h2>
            {principles.map((p) => <div key={p.id ?? p.statement} className="row"><span>{p.statement}</span></div>)}
            {principles.length === 0 && <p className="empty">The interview records five principles here.</p>}
          </div>
        )}

        {tab === "proposals" && (
          <div className="panel">
            <h2>Proposals</h2>
            <Proposals token={token} jarvis={jarvis} />
          </div>
        )}

        {tab === "whisper" && (
          <div className="panel">
            <h2>Morning Whisper</h2>
            <Whisper token={token} jarvis={jarvis} />
          </div>
        )}

        {tab === "runlog" && (
          <div className="panel">
            <h2>Run log</h2>
            <Runs token={token} jarvis={jarvis} />
            {jarvis.feed.slice(-24).reverse().map((e, i) => (
              <div key={i} className="row"><em>{e.type}</em><span>{e.at ? new Date(e.at).toLocaleTimeString() : ""}</span></div>
            ))}
          </div>
        )}

        {tab === "devices" && (
          <div className="panel">
            <h2>This device</h2>
            <div className="row"><span>idle</span><em>{jarvis.report.idle_seconds}s</em></div>
            <div className="row"><span>power</span><em>{jarvis.report.on_ac ? "mains" : "battery"}</em></div>
            <div className="row"><span>GPU</span><em>{jarvis.report.gpu_temp_c ?? "—"}° / {jarvis.report.gpu_used_mb ?? "—"} MB</em></div>
            <input placeholder="device token (from the CLI)" defaultValue={localStorage.getItem("jarvis.token") ?? ""}
                   onChange={(e) => localStorage.setItem("jarvis.token", e.target.value)} />
          </div>
        )}
      </aside>
    </div>
  );
}
