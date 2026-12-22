/* The face: strictly four floating features — eyes, ears, nose, lips — on a transparent canvas.
   No head outline, no skin, no 3D. A rAF loop drives gaze, blinks and micro-motion at 60fps and
   stops by itself when the window is hidden or nothing has moved for a moment (section 11.3). */
import { useEffect, useRef } from "react";

const EYE = { x: 145, y: 105, r: 34 };

export default function Face({ expression, persona = "jarvis", lips: schedule = null }) {
  const gaze = useRef({ x: 0, y: 0 });
  const smooth = useRef({ x: 0, y: 0 });
  const blink = useRef({ phase: 0, at: 1.2 });
  const roll = useRef(0);
  const moodSeen = useRef(null);
  const now = useRef({});            // what to draw this frame; updated on every render
  const draw = useRef(null);
  const start = useRef(() => {});

  const state = expression?.state ?? "idle";
  const eyes = expression?.eyes ?? "neutral";
  const ears = expression?.ears ?? "idle";
  const nose = expression?.nose ?? "neutral";
  const lips = expression?.lips ?? "rest";
  now.current = {
    eyes, ears, nose, lips, state, persona, schedule,
    earTilt: expression?.ear_tilt_deg ?? (persona === "skeptic" ? 8 : persona === "deadpool" ? 12 : 0),
    lipRange: expression?.lip_range ?? (persona === "deadpool" ? 1.3 : persona === "lateral" ? 1.2 : 1),
    blinkRate: expression?.blink_rate ?? 12,
  };

  useEffect(() => {
    const onMove = (e) => {
      gaze.current = { x: (e.clientX / window.innerWidth - 0.5) * 2, y: (e.clientY / window.innerHeight - 0.5) * 2 };
    };
    window.addEventListener("mousemove", onMove);
    return () => window.removeEventListener("mousemove", onMove);
  }, []);

  useEffect(() => {                  // one gesture for the mood of the last answer
    if (expression?.mood && expression.mood !== moodSeen.current) {
      moodSeen.current = expression.mood;
      if (expression.mood === "eye_roll") roll.current = 1;
      if (expression.mood === "surprised") blink.current.at = 9;
      start.current();
    }
  }, [expression?.mood]);

  useEffect(() => {                  // the loop: one rAF chain while visible and something moves
    let raf = 0, last = performance.now(), still = 0;
    const tick = (nowMs) => {
      const dt = Math.min((nowMs - last) / 1000, 0.1);
      last = nowMs;
      const moving = draw.current(dt, nowMs / 1000);
      still = moving ? 0 : still + 1;
      if (document.visibilityState !== "hidden" && still < 90) raf = requestAnimationFrame(tick);
      else raf = 0;
    };
    start.current = () => {
      if (!raf && document.visibilityState === "visible") { last = performance.now(); raf = requestAnimationFrame(tick); }
    };
    const wake = () => start.current();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("mousemove", wake);
    start.current();
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("mousemove", wake);
    };
  }, []);

  draw.current = (dt, t) => {
    const p = now.current, s = smooth.current;
    s.x += (gaze.current.x - s.x) * Math.min(dt * 8, 1);
    s.y += (gaze.current.y - s.y) * Math.min(dt * 8, 1);
    blink.current.at -= dt;
    if (blink.current.at <= 0) {
      blink.current.phase = 1;
      blink.current.at = 60 / Math.max(p.blinkRate, 1) * (0.7 + Math.random() * 0.6);
    }
    blink.current.phase = Math.max(0, blink.current.phase - dt * 7);
    roll.current = Math.max(0, roll.current - dt * 1.6);
    const svg = document.getElementById("face-svg");
    if (svg) render(svg, p, s, blink.current.phase, roll.current, t);
    return Math.abs(gaze.current.x - s.x) > 0.002 || blink.current.phase > 0 || roll.current > 0 ||
           p.ears === "pulse" || p.lips === "speak" || p.state === "speaking";
  };

  return (
    <svg id="face-svg" className="face" viewBox="0 0 420 260" role="img"
         aria-label={`the face: ${persona}, ${state}`}>
      <g className="ears" /><g className="eyes" /><g className="nose" /><g className="lips" />
    </svg>
  );
}

/* Geometry below: every mood and state only changes these four features (section 11.3). */
function render(svg, p, s, blinkPhase, roll, t) {
  const openBase = { neutral: 1, wide: 1.28, narrowed: 0.55, squint_asym: 1, closed: 0.03, wink: 1, eye_roll: 1 }[p.eyes] ?? 1;
  const asym = p.eyes === "squint_asym" || (p.persona === "skeptic" && p.eyes === "neutral");
  const winked = p.eyes === "wink" || (p.persona === "deadpool" && p.eyes === "neutral");
  const irisRoll = roll * -13 + (p.state === "thinking" ? -5 : 0);

  svg.querySelector(".eyes").replaceChildren(...[0, 1].map((side) => {
    const cx = side === 0 ? EYE.x : 420 - EYE.x;
    const open = openBase * (side === 0 && (asym || winked) ? (winked ? 0.18 : 0.6) : 1) * (1 - blinkPhase);
    const h = EYE.r * Math.max(open, 0.02);
    const irisY = Math.min(s.y * 6 + irisRoll, h - 8);
    return el("g", { transform: `translate(${cx + s.x * 7},${EYE.y})` },
      el("path", { class: "lid", d: lidPath(EYE.r, h) }),
      el("circle", { class: "iris", cx: 0, cy: irisY, r: 9 }),
      el("circle", { class: "pupil", cx: 0, cy: irisY, r: 3.6 }));
  }));

  svg.querySelector(".ears").replaceChildren(...[0, 1].map((side) => {
    const tilt = (p.earTilt || 0) * (side === 0 ? 1 : -1);
    const pulsing = p.ears === "pulse" ? 1 + 0.05 * Math.sin(t * (p.state === "listening" ? 6 : 1.6)) : 1;
    return el("g", { transform: `translate(${side === 0 ? 48 : 372},105) rotate(${(side === 0 ? -1 : 1) * (12 + tilt)}) scale(${pulsing})` },
      el("path", { class: "ear", d: "M0,-34 C-14,-22 -14,22 0,34 C-7,18 -7,-18 0,-34 Z" }));
  }));

  const nod = p.nose === "nod" ? 3 * Math.sin(t * 3.4) : 0;
  svg.querySelector(".nose").replaceChildren(el("g", { transform: `translate(210,${150 + nod})` },
    el("path", { class: "nose", d: "M-13,10 C-7,2 7,2 13,10 M-6,14 C-3,17 3,17 6,14" })));

  const speak = (p.lips === "speak" || p.state === "speaking") ? (2.2 + 3.2 * Math.abs(Math.sin(t * 9.7))) * p.lipRange : 0;
  const spoken = p.schedule && (performance.now() - p.schedule.t0) / 1000 < p.schedule.seconds;
  let d;
  if (spoken) {
    d = mouthShape(p.schedule);                      // the sound leads; the mouth follows its clock
  } else {
    d = {
      rest: "M-30,0 C-14,-7 14,-7 30,0 C14,7 -14,7 -30,0 Z",
      smile: "M-32,-2 C-16,12 16,12 32,-2 C16,7 -16,7 -32,-2 Z",
      smirk: "M-28,2 C-12,-4 12,-2 30,-9 C14,4 -12,7 -28,2 Z",
      purse: `M-12,${-2 - speak} C-5,-7 5,-7 12,${-2 - speak} C5,${7 + speak} -5,${7 + speak} -12,${-2 - speak} Z`,
    }[p.lips] ?? "M-30,0 C-14,-7 14,-7 30,0 C14,7 -14,7 -30,0 Z";
  }
  const skew = p.lips === "smirk" || p.persona === "deadpool" ? 1.3 : 1;
  svg.querySelector(".lips").replaceChildren(el("g", { transform: `translate(210,202) scale(${skew},1)` },
    el("path", { class: "lips", d })));
}

// The 8 shapes of section 11.4. Timings name the shape; without them the mouth opens by loudness.
const MOUTHS = {
  closed: "M-30,0 C-14,-3 14,-3 30,0 C14,3 -14,3 -30,0 Z",
  teeth: "M-28,-4 C-12,-7 12,-7 28,-4 C12,4 -12,4 -28,-4 Z",
  tongue: "M-26,-3 C-10,-8 10,-8 26,-3 C14,11 -8,13 -26,2 Z",
  wide: "M-36,-3 C-18,5 18,5 36,-3 C18,1 -18,1 -36,-3 Z",
  open: "M-22,-7 C-8,-13 8,-13 22,-7 C8,15 -8,15 -22,-7 Z",
  round: "M-14,-9 C-4,-13 4,-13 14,-9 C4,13 -4,13 -14,-9 Z",
  relaxed: "M-30,0 C-14,-7 14,-7 30,0 C14,7 -14,7 -30,0 Z",
  rest: "M-26,1 C-12,-3 12,-3 26,1 C12,4 -12,4 -26,1 Z",
};

function mouthShape(schedule) {
  const at = performance.now() - schedule.t0;
  if (schedule.hasTimings) {
    const move = schedule.moves.find((m) => at >= m.at_ms && at < m.at_ms + m.dur_ms);
    return MOUTHS[move?.shape ?? "rest"];
  }
  const level = schedule.loudness[Math.min(Math.floor(at / 50), schedule.loudness.length - 1)] ?? 0;
  return MOUTHS[level < 0.05 ? "rest" : level > 0.5 ? "open" : "relaxed"];
}

function lidPath(r, h) {
  // An upper lid over an implied eye: only the arc and a hint of the lower lid are drawn.
  return `M${-r},0 C${-r},${-h * 1.35} ${r},${-h * 1.35} ${r},0 C${r * 0.55},${Math.min(h * 0.5, 10)} ${-r * 0.55},${Math.min(h * 0.5, 10)} ${-r},0 Z`;
}

function el(name, attrs, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}
