import { useEffect, useReducer, useState } from 'react';
import type { Session } from '../platform/session';
import type { StageStats } from '../render/Stage3D';
import { EMOTIONS, GESTURES, POSTURES } from '../core/protocol';
import { HardcodedBackend } from '../backend/hardcoded/HardcodedBackend';
import type { V3 } from '../core/math';
const MORPHS = ['jawOpen', 'mouthFunnel', 'mouthPucker', 'mouthSmileL', 'mouthSmileR', 'mouthFrownL', 'mouthFrownR', 'mouthRollLower', 'browInnerUp', 'browDownL', 'browDownR', 'eyeBlinkL', 'eyeBlinkR', 'eyeWideL', 'eyeWideR', 'cheekPuff', 'noseSneerL', 'tongueOut'];
const JOINTS = ['pelvis', 'spine', 'chest', 'neck', 'head', 'upperarm_R', 'forearm_R', 'wrist_R', 'upperarm_L', 'forearm_L', 'wrist_L'];
/** Developer rig panel, opened with ?dev. Manual values override every animation layer. */
export default function DevPanel({ s, stats }: { s: Session; stats: StageStats | null }) {
  const [, redraw] = useReducer((n: number) => n + 1, 0), e = s.ctl.engine, b = s.backend, [joint, setJoint] = useState('head'); useEffect(() => { const t = setInterval(redraw, 500); (window as unknown as { avatar: Session }).avatar = s; return () => clearInterval(t); }, [s]);
  const J = e.overrides.joints[joint] ?? [0, 0, 0]; const pose = () => navigator.clipboard?.writeText(JSON.stringify(e.overrides)); const fail = (k: HardcodedBackend['failNext']) => { if (b instanceof HardcodedBackend) { b.failNext = k; s.ctl.say('Tell me a joke'); } };
  return <aside className="dev" aria-label="Developer panel"><details open><summary>Developer</summary>
    <p>{stats ? `${stats.fps.toFixed(0)} fps, 1% low ${stats.low.toFixed(0)}, ${stats.quality}, ${Math.round(stats.triangles / 1000)}k triangles, ${stats.drawCalls} draws, loaded in ${(stats.loadMs / 1000).toFixed(1)} s` : 'Measuring'}</p>
    <h4>Posture</h4><div>{POSTURES.map(p => <button key={p} aria-pressed={e.target === p} onClick={() => e.setPosture(p)}>{p}</button>)}</div>
    <h4>Emotion</h4><div>{EMOTIONS.map(x => <button key={x} aria-pressed={e.emotion === x} onClick={() => e.setEmotion(x, 1)}>{x}</button>)}</div>
    <h4>Gesture</h4><div>{GESTURES.map(g => <button key={g} onClick={() => e.play(g)}>{g}</button>)}</div>
    <h4>Failures</h4><div><button onClick={() => fail('error')}>Brain error</button><button onClick={() => fail('timeout')}>No answer</button><button onClick={() => fail('noAudio')}>Missing audio</button><button onClick={() => fail('noTimings')}>No timings</button><button onClick={() => b instanceof HardcodedBackend && b.dropLink()}>Drop link</button></div>
    <details><summary>Joint</summary><select value={joint} onChange={x => setJoint(x.target.value)}>{JOINTS.map(j => <option key={j}>{j}</option>)}</select>{[0, 1, 2].map(i => <label key={i}>{'xyz'[i]} <input type="range" min={-90} max={90} value={J[i]} onChange={x => { const n = [...J] as V3; n[i] = +x.target.value; e.overrides.joints[joint] = n; redraw(); }} /></label>)}</details>
    <details><summary>Face shapes</summary>{MORPHS.map(m => <label key={m}>{m} <input type="range" min={0} max={1} step={.02} value={e.overrides.morphs[m] ?? 0} onChange={x => { e.overrides.morphs[m] = +x.target.value; redraw(); }} /></label>)}</details>
    <div><button onClick={() => { e.overrides = { joints: {}, morphs: {} }; redraw(); }}>Reset overrides</button><button onClick={pose}>Copy pose JSON</button></div>
    <details><summary>Log ({s.ctl.fsm.rejected.length + s.ctl.gate.log.length})</summary><pre>{[...s.ctl.fsm.rejected.map(r => r.what), ...s.ctl.gate.log].slice(-12).join('\n') || 'Nothing rejected'}</pre></details>
  </details></aside>;
}
