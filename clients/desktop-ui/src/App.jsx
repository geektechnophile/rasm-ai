/* The JARVIS × Jinx surface, per the uploaded dynamic UX design sheets.
   Header + live control bar + four sheets: Triad (desktop dock, phone, watch),
   Expressions, Turnaround, Tokens. The control bar drives the local avatar
   router; the desktop card holds the conversation. Everything stays offline. */
import { useEffect, useRef, useState } from "react";
import Jinx, { jinxExpression } from "./Jinx.jsx";
import Dashboard from "./Dashboard.jsx";
import Interview from "./Interview.jsx";
import useJarvis from "./useJarvis.js";

const AVATAR_WS = location.protocol === "app:" ? "ws://127.0.0.1:8765/avatar" : "ws://" + location.host + "/avatar";
const AVATAR_EVENT = "/internal/v1/avatar/event";

const STATES = ["IDLE", "WALKING", "LISTENING", "SPEAKING", "EXCITED", "ANGRY", "LAUGHING", "SLEEPING"];
const PERSONAS = ["architect", "skeptic", "lateral", "deadpool"];

const RENDER = {
  sly_smirk: "/jinx/jinx_3d_expr_sly_smirk.png", bored: "/jinx/jinx_3d_expr_bored.png",
  angry_soot: "/jinx/jinx_3d_expr_angry_soot.png", manic_pink: "/jinx/jinx_3d_expr_manic_pink.png",
  scream_rage: "/jinx/jinx_3d_expr_scream_rage.png", sad_downturned: "/jinx/jinx_3d_expr_sad_downturned.png",
};
const TURN = ["/jinx/jinx_3d_000_front.png", "/jinx/jinx_3d_315_fr34.png"];
const TOKENS = {
  states: STATES, personas: PERSONAS,
  intensity: { min: 0, max: 1, step: 0.05 },
  motion: { crossfade_ms: 200, rate_sleep: 0.55, rate_speaking: 1.08, bob_s: 6 },
  watch_summary: { max: 140, deadpool: "one sentence, in code" },
  endpoints: { ws: "/avatar", event: "/internal/v1/avatar/event" },
};

export default function App() {
  const jarvis = useJarvis();
  const [interviewed, setInterviewed] = useState(() => localStorage.getItem("jarvis.interviewed") === "1");
  const [tab, setTab] = useState("triad");
  const [state, setState] = useState("IDLE");
  const [persona, setPersona] = useState("architect");
  const [intensity, setIntensity] = useState(0.6);
  const [caption, setCaption] = useState("");
  const [connected, setConnected] = useState(false);
  const socket = useRef(null);

  // The live avatar stream: one WebSocket, reconnects quietly.
  useEffect(() => {
    let alive = true, retry;
    const connect = () => {
      const ws = new WebSocket(AVATAR_WS);
      socket.current = ws;
      ws.onopen = () => alive && setConnected(true);
      ws.onmessage = (m) => {
        try {
          const e = JSON.parse(m.data);
          if (e.type === "avatar.event") {
            setState(e.payload.state); setPersona(e.payload.persona);
            setIntensity(e.payload.intensity); setCaption(e.payload.caption || "");
          }
        } catch { /* torn frame */ }
      };
      ws.onclose = () => { if (!alive) return; setConnected(false); retry = setTimeout(connect, 1500); };
      ws.onerror = () => ws.close();
    };
    connect();
    return () => { alive = false; clearTimeout(retry); socket.current?.close(); };
  }, []);

  const push = (next) => {
    fetch(AVATAR_EVENT, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mood: next.state, persona: next.persona, intensity: next.intensity,
                             caption: next.caption ?? caption }) }).catch(() => {});
  };

  const expr = jinxExpression({ eyes: state.toLowerCase() }, persona, state.toLowerCase());
  const personaMood = jarvis.messages.at(-1)?.persona ?? persona;

  return (
    <div className="studio">
      <header>
        <div className="brand">
          <span className={"dot" + (connected ? " on" : "")} />
          <h1>JARVIS × JINX</h1>
          <span className="pill green">100% Offline Air-Gapped</span>
          <span className="pill">{connected ? "live" : "resting"}</span>
        </div>
        <nav className="tabs">
          {["triad", "expressions", "turnaround", "tokens", "console"].map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>{t}</button>
          ))}
        </nav>
      </header>

      <div className="control-bar">
        <div className="ctrl-group">
          <span className="ctrl-label">State</span>
          {STATES.map((s) => (
            <button key={s} className={"chip-btn" + (state === s ? " active" : "")}
              onClick={() => { setState(s); push({ state: s, persona, intensity }); }}>{s.toLowerCase()}</button>
          ))}
        </div>
        <div className="ctrl-group">
          <span className="ctrl-label">Persona</span>
          {PERSONAS.map((p) => (
            <button key={p} className={"chip-btn" + (persona === p ? " active" : "")}
              onClick={() => { setPersona(p); push({ state, persona: p, intensity }); }}>{p}</button>
          ))}
        </div>
        <div className="ctrl-group">
          <span className="ctrl-label">Intensity</span>
          <input type="range" min="0" max="1" step="0.05" value={intensity}
            onChange={(e) => setIntensity(+e.target.value)}
            onPointerUp={() => push({ state, persona, intensity })} />
          <span className="pill">{Math.round(intensity * 100)}%</span>
        </div>
      </div>

      <main>
        {tab === "triad" && (
          <div className="triad-grid">
            <section className="device-card desk">
              <div className="card-head"><span className="pill">Live Dock</span><span className="pill green">{state.toLowerCase()}</span></div>
              <div className="stage">
                <Jinx expression={{ eyes: state.toLowerCase() }} persona={personaMood} mood={state.toLowerCase()} />
                <img className="pip" src={RENDER[expr]} alt={expr} />
              </div>
              <div className="reply" id="deskReply">
                {jarvis.messages.slice(-3).map((m, i) => (
                  <p key={i} className={m.role}>{m.text}</p>
                ))}
                {!jarvis.messages.length && <p className="muted">{caption || "Say the word."}</p>}
              </div>
              <form className="say" onSubmit={(e) => {
                e.preventDefault();
                const text = e.target.elements.say.value.trim();
                if (text) { jarvis.send(text); e.target.reset(); }
              }}>
                <input name="say" placeholder="Talk to JARVIS…" autoComplete="off" />
                <button className="chip-btn active">send</button>
              </form>
            </section>

            <section className="device-card phone">
              <div className="card-head"><span className="pill">Phone</span></div>
              <div className="phone-frame">
                <img src={RENDER[expr]} alt="" />
                <p className="caption">{caption || state.toLowerCase()}</p>
              </div>
            </section>

            <section className="device-card watch">
              <div className="card-head"><span className="pill">Watch</span></div>
              <div className="oled">
                <img src={RENDER[expr]} alt="" />
                <p>{(caption || state).slice(0, 60)}</p>
              </div>
            </section>
          </div>
        )}

        {tab === "expressions" && (
          <div className="expr-matrix">
            {Object.entries(RENDER).map(([name, src]) => (
              <button key={name} className={"expr-cell" + (expr === name ? " active" : "")}
                onClick={() => push({ state, persona, intensity, caption: name })}>
                <img src={src} alt={name} /><span>{name.replace(/_/g, " ")}</span>
              </button>
            ))}
          </div>
        )}

        {tab === "turnaround" && (
          <div className="turn-grid">
            {TURN.map((src) => <img key={src} src={src} alt="" />)}
            <p className="muted">The 360° turnaround set (six angles) drops in from the Jinx package.</p>
          </div>
        )}

        {tab === "tokens" && (
          <div className="tokens">
            <h3>Live AvatarEvent &amp; Motion Tokens</h3>
            <pre>{JSON.stringify(TOKENS, null, 2)}</pre>
            <h3>Palette</h3>
            <div className="swatches">
              {[["bg", "#070a10"], ["surface", "#0f141f"], ["cyan", "#1890C2"], ["pink", "#c94b78"], ["ok", "#34d399"], ["text", "#eef3fb"]].map(([n, hex]) => (
                <span key={n} className="swatch"><i style={{ background: hex }} />{n} {hex}</span>
              ))}
            </div>
          </div>
        )}

        {tab === "console" && (interviewed
          ? <Dashboard jarvis={jarvis} />
          : <Interview onDone={() => { localStorage.setItem("jarvis.interviewed", "1"); setInterviewed(true); }} />)}
      </main>
    </div>
  );
}
