import { describe, expect, it } from 'vitest';
import { AvatarEngine, type PoseOut } from '../src/core/engine';
import { EventGate } from '../src/core/eventGate';
import { closure, sampleMouth } from '../src/core/lipsync';
import { add, qconj, qmul, qrot, toEuler, type Q, type V3 } from '../src/core/math';
import { solePoints } from '../src/core/motion';
import { armPose, WALK_SPEED } from '../src/core/postures';
import { GESTURE } from '../src/core/presets';
import { checkEvent, EMOTIONS, GESTURES, POSTURES, type Conversation, type SpeechSegment } from '../src/core/protocol';
import { readSettings } from '../src/core/settings';
import { postureRoute, StateMachine } from '../src/core/stateMachine';
import { findReply, PROMPTS } from '../src/backend/hardcoded/HardcodedBackend';
import replies from '../src/backend/hardcoded/replies.json';
import speech from '../src/backend/hardcoded/speech.json';
type Clip = { duration: number; visemes: SpeechSegment['visemes']; words: SpeechSegment['words'] }; const clips = speech as unknown as Record<string, Clip>;
const CAM: V3 = [0, 1.25, 3], DT = 1 / 60, IN = { camera: CAM, speech: null, userLevel: null }; const run = (e: AvatarEngine, sec: number, f?: (p: PoseOut, t: number) => void) => { let p!: PoseOut; for (let i = 0; i < sec * 60; i++) { p = e.update(DT, IN); f?.(p, i * DT); } return p; };
const I: Q = [0, 0, 0, 1];
function ankle(p: PoseOut, s: 'R' | 'L'): V3 { const k = s === 'R' ? -1 : 1, q = p.joints; const pq = q.get('pelvis') ?? I, tq = qmul(pq, q.get('thigh_' + s)!), sq = qmul(tq, q.get('shin_' + s)!); return add(add(add(add([0, .909, 0], p.pelvis), qrot(pq, [k * .075, -.036, 0])), qrot(tq, [k * .023, -.413, 0])), qrot(sq, [k * .026, -.319, -.0228])); }
const angle = (a: Q, b: Q) => { const d = qmul(qconj(a), b); return 2 * Math.acos(Math.min(1, Math.abs(d[3]))) * 180 / Math.PI; };

describe('postures', () => {
  it('routes sleeping to walking through sitting and standing', () => { expect(postureRoute('sleeping', 'walking')).toEqual(['sitting', 'standing', 'walking']); for (const a of POSTURES) for (const b of POSTURES) if (a !== b) expect(postureRoute(a, b).at(-1)).toBe(b); });
  it('reaches every posture from every other without a snap', () => {
    let worst = 0, where = '';
    for (const a of POSTURES) for (const b of POSTURES) { if (a === b) continue; const e = new AvatarEngine(3); e.setPosture(a); run(e, a === 'turning' || a === 'bending' ? 1.6 : 6); e.setPosture(b); const seen: string[] = []; e.onPosture = p => seen.push(p); let last: Map<string, Q> | null = null; run(e, 8, p => { if (last) p.joints.forEach((q, n) => { if (n.startsWith('eye')) return; const v = angle(last!.get(n) ?? I, q); if (v > worst) { worst = v; where = `${a}->${b} ${n}`; } }); last = new Map(p.joints); }); expect(seen.includes(b) || b === e.posture, `${a}->${b}`).toBe(true); }
    expect(worst, where).toBeLessThan(14); // degrees per frame at 60 fps
  });
  it('keeps both feet planted while standing for five minutes', () => { const e = new AvatarEngine(5); let moved = 0, prev: V3 | null = null; run(e, 300, p => { const a = ankle(p, 'L'); if (prev && a[1] < .145) moved = Math.max(moved, Math.hypot(a[0] - prev[0], a[2] - prev[2])); prev = a; }); expect(moved).toBeLessThan(.0025); });
  const sole = (p: PoseOut, s: 'R' | 'L') => { const j = p.joints, q = ['thigh_', 'shin_', 'ankle_'].reduce((a, n) => qmul(a, j.get(n + s) ?? I), j.get('pelvis') ?? I), a = ankle(p, s); return solePoints(s, q, toEuler(q)[0]).map(v => add(a, v)); };
  it('walks without sliding: the part of the sole on the floor moves with the floor', () => {
    const e = new AvatarEngine(5); e.setPosture('walking'); run(e, 3); const slip: number[] = []; let prev: V3[][] | null = null;
    run(e, 6, p => { const now = (['R', 'L'] as const).map(s => sole(p, s)); now.forEach((f, i) => { const o = prev?.[i]; if (!o) return; let k = 0; f.forEach((v, n) => { if (v[1] < f[k]![1]) k = n; }); if (f[k]![1] < .003 && o[k]![1] < .003) slip.push(Math.abs((o[k]![2] - f[k]![2]) / DT - WALK_SPEED)); }); prev = now; });
    slip.sort((x, y) => x - y); expect(slip.length).toBeGreaterThan(300); expect(slip[slip.length >> 1]!).toBeLessThan(.02); expect(slip[Math.floor(slip.length * .9)]!).toBeLessThan(.09); // m/s
  });
  it('walks without a jerk, across the loop and when starting and stopping', () => {
    const e = new AvatarEngine(5); let a: V3 | null = null, b: V3 | null = null, worst = 0; const see = (p: PoseOut) => { if (a && b) worst = Math.max(worst, ...[0, 1, 2].map(i => Math.abs(p.pelvis[i]! - 2 * b![i]! + a![i]!) / DT)); a = b; b = p.pelvis; };
    run(e, 2, see); e.setPosture('walking'); run(e, 14, see); e.setPosture('standing'); run(e, 4, see); expect(e.posture).toBe('standing'); expect(worst).toBeLessThan(.06); // m/s from one frame to the next
  });
  it('never puts a boot into the floor, in any posture or change', () => {
    let low = 9, where = ''; for (const a of ['standing', 'walking', 'sitting', 'leaning', 'bending', 'turning'] as const) for (const b of ['standing', 'walking', 'sitting', 'sleeping', 'turning'] as const) { const e = new AvatarEngine(3), see = (p: PoseOut) => { for (const s of ['R', 'L'] as const) for (const v of sole(p, s)) if (v[1] < low) { low = v[1]; where = `${a}->${b}`; } }; e.setPosture(a); run(e, 3, see); e.setPosture(b); run(e, 6, see); }
    expect(low, where).toBeGreaterThan(-.004);
  });
  it('ends bending and turning by itself', () => { for (const p of ['bending', 'turning'] as const) { const e = new AvatarEngine(1); e.setPosture(p); run(e, 9); expect(e.posture).toBe('standing'); } });
});
describe('states', () => {
  it('runs every conversation, emotion and posture combination with finite values', () => { for (const c of ['idle', 'listening', 'thinking', 'speaking'] as Conversation[]) for (const em of EMOTIONS) for (const p of POSTURES) { const e = new AvatarEngine(2); e.conversation = c; e.setEmotion(em, 1); e.setPosture(p); const o = run(e, .8); for (const q of o.joints.values()) expect(q.every(Number.isFinite)).toBe(true); for (const v of Object.values(o.morphs)) expect(v >= 0 && v <= 1).toBe(true); } });
  it('refuses to listen or speak while asleep and logs it', () => { const m = new StateMachine(); expect(m.go('listening', 'sleeping')).toBe(false); expect(m.rejected).toHaveLength(1); });
  it('never moves the speech mouth while listening or thinking', () => { for (const c of ['listening', 'thinking'] as const) { const e = new AvatarEngine(4); e.conversation = c; run(e, 20, p => { expect(p.speechMouth).toBe(0); expect(p.morphs.jawOpen ?? 0).toBeLessThan(.01); }); } });
  it('changes the thinking pose after eight seconds', () => { const e = new AvatarEngine(4); e.conversation = 'thinking'; const a = run(e, 5).joints.get('upperarm_L')!, b = run(e, 5).joints.get('upperarm_L')!; expect(angle(a, b)).toBeGreaterThan(10); });
  it('refuses gestures while asleep, plays them while walking', () => { const e = new AvatarEngine(1); e.setPosture('sleeping'); run(e, 7); expect(e.play('wave')).toBe(false); e.setPosture('walking'); run(e, 8); expect(e.play('wave')).toBe(true); });
  it('has at least 20 gestures, all with known arm poses', () => { expect(GESTURES.length).toBeGreaterThanOrEqual(20); for (const g of GESTURES) for (const s of ['R', 'L'] as const) { const u = GESTURE[g][s]; if (u) expect(() => armPose(u.arm, s)).not.toThrow(); } });
  it('varies blinks between about 3 and 5 seconds, with some doubles', () => { const e = new AvatarEngine(9); const t: number[] = []; let shut = false; run(e, 240, (p, s) => { const c = (p.morphs.eyeBlinkL ?? 0) > .9; if (c && !shut) t.push(s); shut = c; }); const g = t.slice(1).map((x, i) => x - t[i]!); expect(g.some(x => x < .5)).toBe(true); expect(Math.max(...g)).toBeLessThan(6); expect(new Set(g.map(x => x.toFixed(1))).size).toBeGreaterThan(10); });
});
describe('lip sync', () => {
  it('seals the lips on every p, b and m inside the detectability window', () => { let n = 0; for (const [id, c] of Object.entries(clips)) for (const [v, a, b] of c.visemes) if (v === 'MBP') { n++; let ok = false; for (let t = a - .045; t <= b + .125; t += .005) { const m = sampleMouth(c.visemes, t); if (closure(c.visemes, t) > .95 && (m.jawOpen ?? 0) < .05) ok = true; } expect(ok, `${id} ${a}`).toBe(true); } expect(n).toBeGreaterThan(50); });
  it('returns to rest within 200 ms of the last sound', () => { for (const c of Object.values(clips)) { const end = c.visemes.filter(v => v[0] !== 'sil').at(-1)![2]; expect(sampleMouth(c.visemes, end + .1).jawOpen ?? 0).toBeLessThan(.02); } });
  it('opens at the right moment, never late', () => { let worst = -9, best = 9; for (const c of Object.values(clips)) for (const [v, a, b] of c.visemes) { if (v !== 'AA' || b - a < .06) continue; let peak = 0, at = 0; for (let t = a - .2; t < b + .2; t += .005) { const j = sampleMouth(c.visemes, t).jawOpen ?? 0; if (j > peak + 1e-6) { peak = j; at = t; } } worst = Math.max(worst, at - b); best = Math.min(best, at - a); } expect(worst).toBeLessThan(.125); expect(best).toBeGreaterThan(-.2); });
});
describe('contract and data', () => {
  const env = { v: 1, sessionId: 's', seq: 1, ts: 0 };
  it('accepts every hardcoded reply and rejects bad events', () => { for (const r of replies) r.sentences.forEach((s, i) => { const c = clips[`${r.id}-${i + 1}`]!; expect(c, `${r.id}-${i + 1}`).toBeTruthy(); const g = 'gesture' in s ? { gesture: { name: s.gesture, word: 0 } } : {}; expect(checkEvent({ ...env, type: 'speech', payload: { replyId: 'x', index: i, text: s.text, audioUrl: 'a.mp3', duration: c.duration, visemes: c.visemes, words: c.words, emotion: s.emotion, intensity: s.intensity, ...g } })).toBeNull(); if ('on' in s) expect(c.words.some(w => w[0].toLowerCase() === s.on), `${r.id} ${s.on}`).toBe(true); }); expect(checkEvent({ ...env, v: 2, type: 'gesture', payload: { name: 'wave' } })).toMatch(/version/); expect(checkEvent({ ...env, type: 'gesture', payload: { name: 'nope' } })).toBeTruthy(); });
  it('drops duplicate and late events, accepts a new session', () => { const g = new EventGate(), e = (seq: number, s = 's') => ({ ...env, sessionId: s, seq, type: 'gesture', payload: { name: 'wave' } }); expect([e(1), e(1), e(3), e(2), e(1, 't')].map(x => g.accept(x))).toEqual([true, false, true, false, true]); });
  it('answers every suggested line with its own reply', () => { for (const p of PROMPTS) expect(findReply(p.text).try, p.text).toBe(p.text); expect(findReply('what is the capital of peru').id).toBe('unclear'); expect(findReply('').id).toBe('silence'); });
  it('never laughs at sad or serious messages', () => { for (const t of ['my dog died', 'I failed my exam', 'I am so lonely', 'someone stole my car']) expect(findReply(t).sentences.every(s => s.emotion !== 'laughing' && s.emotion !== 'excited'), t).toBe(true); });
  it('survives damaged settings', () => { expect(readSettings('{bad', false).volume).toBe(.9); expect(readSettings('{"volume":99,"mic":"x"}', false)).toMatchObject({ volume: .9, mic: 'hold' }); expect(readSettings(null, true).motion).toBe('reduced'); });
});
