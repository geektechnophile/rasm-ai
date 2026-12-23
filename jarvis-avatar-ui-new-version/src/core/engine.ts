import type { Conversation, Emotion, Gesture, Posture, SpeechSegment } from './protocol';
import { add, clamp, cross, damp, dot, drift, ease, len, lerp, norm, qaxis, qconj, qeuler, qframe, qmul, qrot, rng, scale, sub, D2R, type Q, type V3, qslerp } from './math';
import { EMOTION, GESTURE, HANDS, type ArmUse } from './presets';
import { sampleMouth, volumeMouth, type Morphs } from './lipsync';
import { ANKLE, armPose, AUTO_END, BLEND, idleBody, mixArm, mixFrame, mixHand, postureFrame, moveFor, walkCanStop, type Rest, STANDING_COUNT, type Arm, type Foot, type Frame } from './postures';
import { soleDrop, toeBend } from './motion';
import { gestureAllowed, nextPosture } from './stateMachine';

const PELVIS: V3 = [0, .909, 0], HIP: V3 = [.075, -.036, 0], KNEE: V3 = [.023, -.413, -0.0098], ANK: V3 = [.026, -.319, -0.0228];
const mx = (v: V3, s: number): V3 => [v[0] * s, v[1], v[2]];
const FINGER = (() => { // curl axes in the hand's rest frame
  const make = (s: number): V3 => { const dn = norm([-.068 * .55 * s, -.223, .052 * 1.15]); const x: V3 = [s, 0, 0]; let pal = norm(sub(x, scale(dn, dot(x, dn)))), th = norm(cross(pal, dn)); if (th[2] < 0) th = scale(th, -1); const a = 24 * D2R; pal = add(scale(pal, Math.cos(a)), scale(th, Math.sin(a))); return norm(cross(dn, pal)); };
  return { R: make(1), L: make(-1) };
})();

export interface EngineInput {
  /** Camera position in world space: eye contact targets the viewer, no webcam involved. */
  camera: V3;
  /** Speech segment being played and its audio clock in seconds, or null. */
  speech: { seg: SpeechSegment; time: number; level: number } | null;
  /** Microphone level 0..1 while listening, or null when unknown. */
  userLevel: number | null;
}
export interface PoseOut {
  rootPos: V3; rootQ: Q; pelvis: V3; joints: Map<string, Q>; morphs: Morphs;
  dent: number; lounge: number; crate: number; floorSpeed: number; heading: number; speechMouth: number;
}
interface Active { name: Gesture; t: number; cut: number }

/** Arm bones on the character's left, relative to their parent; palm normal and finger direction at rest. */
const ARM: Record<"spine" | "chest" | "shoulder" | "upper" | "elbow" | "wrist" | "palm" | "fingers", V3> = { spine: [0, .093, 0], chest: [0, .13, 0], shoulder: [.042, .181, -.0146], upper: [.085, -.029, -.0211], elbow: [.060, -.218, .0065], wrist: [.068, -.223, .052], palm: [-0.9018, -0.0357, 0.4307], fingers: [0.1599, -0.9534, 0.2557] };
/** Layer order: posture < idle < emotion < conversation < gesture < gaze < face < speech < manual override. */
export class AvatarEngine {
  conversation: Conversation = 'idle';
  emotion: Emotion = 'neutral'; intensity = 0;
  emotionScale = 1; motion = 1;
  overrides = { joints: {} as Record<string, V3>, morphs: {} as Morphs };
  onPosture: (p: Posture) => void = () => {};
  onReject: (what: string) => void = () => {};
  posture: Posture = 'standing'; target: Posture = 'standing';
  private rand: () => number; private t = 0;
  private from: Posture = 'standing'; private fromClock = 0; private clock = 10; private blend = 1; private frozen: Frame | null = null;
  private stand = { a: 0, b: 0, t: 1, next: 7 };
  private emo: Record<string, number> = {}; private conv = { listening: 0, thinking: 0, speaking: 0 };
  private acts: Active[] = []; private think = { t: 0, v: 0, w: [0, 0, 0] };
  private blink = { t: 9, next: 2, again: false }; private gz = { yaw: 0, pitch: 0, hy: 0, hp: 0, away: 0, ay: 0, ap: 0, next: 4, sx: 0, sy: 0, sn: 0 };
  private nod = { t: 9, amp: 0, voiced: 0, quiet: 0, last: 9 }; private speechW = 0; private mouth: Morphs = {}; private lastFrame: Frame;
  constructor(seed = 7) { this.rand = rng(seed); this.lastFrame = postureFrame('standing', 0, this.stand, 1); }

  setEmotion(e: Emotion, i: number) { this.emotion = e; this.intensity = clamp(i); }
  setPosture(p: Posture) { this.target = p; if (p === this.posture && (p === 'turning' || p === 'bending')) this.clock = 0; }
  play(g: Gesture): boolean {
    if (!gestureAllowed(this.posture, g)) { this.onReject(`gesture ${g} while ${this.posture}`); return false; }
    for (const a of this.acts) if (a.cut < 0) a.cut = 0;
    this.acts.push({ name: g, t: 0, cut: -1 }); if (this.acts.length > 4) this.acts.shift(); return true;
  }
  /** Ends every gesture smoothly, for interruptions. */
  relax() { for (const a of this.acts) if (a.cut < 0) a.cut = 0; }
  get activeGesture() { return this.acts.find(a => a.cut < 0)?.name ?? null; }
  get settled() { return this.blend >= 1 && this.posture === this.target; }

  private postures(dt: number): Frame {
    this.clock += dt; this.fromClock += dt;
    let move = moveFor(this.from, this.posture); if (this.blend < 1) this.blend = Math.min(1, this.blend + dt / (move?.time ?? BLEND[this.posture]));
    const end = AUTO_END[this.posture]; if (end && this.clock > end && this.target === this.posture) this.target = 'standing';
    if (this.blend >= 1 && this.posture !== this.target && !(this.posture === 'walking' && !walkCanStop(this.clock))) {
      const n = nextPosture(this.posture, this.target); this.from = this.posture; this.fromClock = this.clock; this.posture = n; this.clock = 0; this.blend = 0; move = moveFor(this.from, n); this.onPosture(n);
      if (n === 'sleeping') this.relax();
    }
    const s = this.stand; s.t = Math.min(1, s.t + dt / 1.6);
    if (this.posture === 'standing') { s.next -= dt; if (s.next <= 0 && s.t >= 1) { s.a = s.b; s.b = (s.a + 1 + Math.floor(this.rand() * (STANDING_COUNT - 1))) % STANDING_COUNT; s.t = 0; s.next = 7 + this.rand() * 9; } }
    const cur = postureFrame(this.posture, this.clock, s, this.motion);
    if (this.blend >= 1) return cur; const old = postureFrame(this.from, this.fromClock, s, this.motion); return move ? move.at(this.blend * move.time, old, cur) : mixFrame(old, cur, ease(this.blend));
  }
  private armFor(use: ArmUse, side: 'R' | 'L') { return { arm: armPose(use.arm, side), hand: HANDS[use.hand] as unknown as number[] }; }

  update(dt: number, inp: EngineInput): PoseOut {
    dt = clamp(dt, 0, .25); this.t += dt; const T = this.t, m = this.motion;
    const f = this.postures(dt); this.lastFrame = f;
    const awake = 1 - f.eyesShut, J: Record<string, V3> = {}, M: Morphs = {};
    const plus = (k: string, v: V3, w = 1) => { const a = J[k] ?? (J[k] = [0, 0, 0]); a[0] += v[0] * w; a[1] += v[1] * w; a[2] += v[2] * w; };
    const face = (s: Morphs, w = 1) => { for (const k in s) M[k] = (M[k] ?? 0) + s[k]! * w; };
    for (const k in f.body) plus(k, f.body[k]!);
    let armR: Arm = { ...f.armR }, armL: Arm = { ...f.armL }, handR = f.handR, handL = f.handL;

    // idle
    const energy = 1 + (EMOTION[this.emotion].energy - 1) * this.intensity * this.emotionScale;
    const idle = idleBody(T, f.eyesShut > .5 ? 11 : 15 * lerp(1, energy, .4), m * lerp(.25, 1, awake) * energy); const idleArm: Record<string, V3> = {};
    for (const k in idle.body) { if (k.startsWith('forearm') || k.startsWith('shoulder')) idleArm[k] = idle.body[k]!; else plus(k, idle.body[k]!); }
    const pelvis: V3 = add(f.pelvis, scale(idle.sway, awake * f.plant));

    // emotion
    const live = f.eyesShut > .5 ? 0 : this.intensity * this.emotionScale;
    for (const e of Object.keys(EMOTION) as Emotion[]) {
      const w = this.emo[e] = damp(this.emo[e] ?? 0, e === this.emotion ? live : 0, .22, dt); if (w < .002) continue;
      face(EMOTION[e].face, w); for (const k in EMOTION[e].body) { const v = EMOTION[e].body[k]!; if (k.startsWith('shoulder')) idleArm[k] = add(idleArm[k] ?? [0, 0, 0], scale(v, w)); else plus(k, v, w * lerp(.4, 1, m)); }
      if (e === 'laughing') { const s = Math.sin(T * 26) * w * m; plus('chest', [s * 1.4, 0, 0]); plus('head', [s * .8, 0, 0]); }
    }

    { let other = 0; for (const e in this.emo) if (e !== 'neutral') other += this.emo[e]!; const rest = clamp(1 - other) * awake; face({ mouthSmileL: .22, mouthSmileR: .13, browInnerUp: .2, browOuterUpL: .1, browOuterUpR: .1, eyeSquintL: .1, eyeSquintR: .1, cheekSquintL: .12, cheekSquintR: .1 }, rest); }

    // conversation
    const c = this.conv; c.listening = damp(c.listening, this.conversation === 'listening' ? 1 : 0, .18, dt); c.thinking = damp(c.thinking, this.conversation === 'thinking' ? 1 : 0, .28, dt); c.speaking = damp(c.speaking, this.conversation === 'speaking' ? 1 : 0, .2, dt);
    plus('spine', [2.5, 0, 0], c.listening); plus('chest', [2, 0, 0], c.listening); plus('head', [0, 0, 7 + 2 * drift(T, 3)], c.listening); face({ browInnerUp: .22, browOuterUpL: .15, browOuterUpR: .15 }, c.listening);
    const N = this.nod; N.t += dt; N.last += dt;
    if (this.conversation === 'listening') {
      if (inp.userLevel === null) { if (N.last > 3.2 + drift(T, 21) * 1.3) { N.t = 0; N.last = 0; N.amp = .8; } }
      else if (inp.userLevel > .12) { N.voiced += dt; N.quiet = 0; }
      else { N.quiet += dt; if (N.quiet > .25 && N.voiced > .6 && N.last > 2.2) { N.t = 0; N.last = 0; N.amp = clamp(.6 + N.voiced * .12, .6, 1.1); N.voiced = 0; } }
    } else N.voiced = 0;
    if (N.t < .9) plus('head', [Math.sin(N.t / .9 * Math.PI * 2 - .5) * 6 * N.amp * Math.sin(N.t / .9 * Math.PI), 0, 0]);
    const TH = this.think, freeArms = f.lounge > .5 && f.eyesShut > .1 ? 0 : f.floorSpeed > .1 || f.crate > .1 ? 0 : 1;
    if (this.conversation === 'thinking') { TH.t += dt; if (TH.t > 7.5) { TH.t = 0; TH.v = (TH.v + 1) % 3; } } else if (c.thinking < .02) { TH.t = 0; }
    for (let i = 0; i < 3; i++) TH.w[i] = damp(TH.w[i]!, this.conversation === 'thinking' && TH.v === i ? 1 : 0, .3, dt);
    { const [w0, w1, w2] = TH.w as [number, number, number];
      if (w0 > .003) { const k = ease(w0) * freeArms, r = this.armFor({ arm: 'chin', hand: 'fist' }, 'R'); armR = mixArm(armR, r.arm, k); handR = mixHand(handR, r.hand, k); plus('head', [2, 4, 7], w0); }
      if (w1 > .003) { const k = ease(w1) * freeArms; const r = this.armFor({ arm: 'cross', hand: 'grip' }, 'R'), l = this.armFor({ arm: 'cross', hand: 'grip' }, 'L'); armR = mixArm(armR, r.arm, k); armL = mixArm(armL, l.arm, k); handR = mixHand(handR, r.hand, k); handL = mixHand(handL, l.hand, k); plus('head', [4, -5, -6], w1); }
      if (w2 > .003) { const k = ease(w2) * freeArms, l = this.armFor({ arm: 'hip', hand: 'grip' }, 'L'); armL = mixArm(armL, l.arm, k); handL = mixHand(handL, l.hand, k); plus('head', [-4, 6, 5], w2); }
      face({ browDownR: .35, browDownL: .2, browOuterUpL: .3, mouthPucker: .16, mouthLeft: .22, eyeSquintL: .15, eyeSquintR: .22 }, c.thinking); }
    if (c.speaking > .01) {
      const l = c.speaking * .2 * freeArms * (f.lounge > .5 ? .5 : 1), bR = armPose('beat', 'R'), bL = armPose('beat', 'L'); armR = mixArm(armR, bR, l); armL = mixArm(armL, bL, l * .7);
      const s = inp.speech; if (s) { let nod = 0, side = 0; s.seg.words.forEach(([w, a, b], i) => { if (w.length < 4) return; const d = (s.time - a) / Math.max(.32, b - a + .12); if (d > 0 && d < 1) { nod += Math.sin(d * Math.PI) * (2 + (i % 3)); side += Math.sin(d * Math.PI) * ((i % 2) * 2 - 1) * 2; } }); plus('head', [nod * energy, side * .8, side], c.speaking * lerp(.5, 1, m)); plus('chest', [nod * .3, side * .6, 0], c.speaking); face({ browInnerUp: nod * .05, browOuterUpL: nod * .03, browOuterUpR: nod * .03 }, c.speaking); }
    }

    // gestures: replace the arms, add to the body
    this.acts = this.acts.filter(a => { const g = GESTURE[a.name]; return a.cut >= 0 ? a.cut < .3 : a.t < g.stroke + g.hold + g.ret; });
    for (const a of this.acts) {
      const g = GESTURE[a.name]; a.t += dt; if (a.cut >= 0) a.cut += dt;
      let w = ease(a.t / g.stroke) * (1 - ease((a.t - g.stroke - g.hold) / g.ret)); if (a.cut >= 0) w *= 1 - ease(a.cut / .3);
      const k = w * lerp(.7, 1, m);
      if (g.R) { const r = this.armFor(g.R, 'R'); armR = mixArm(armR, r.arm, k); handR = mixHand(handR, r.hand, w); }
      if (g.L) { const l = this.armFor(g.L, 'L'); armL = mixArm(armL, l.arm, k); handL = mixHand(handL, l.hand, w); }
      if (g.body) for (const j in g.body) { if (j.startsWith('shoulder')) idleArm[j] = add(idleArm[j] ?? [0, 0, 0], scale(g.body[j]!, k)); else plus(j, g.body[j]!, k); }
      if (g.osc) { const o = Math.sin((a.t - g.stroke) * 2 * Math.PI * g.osc.hz) * ease((a.t - g.stroke) / .12) * w * lerp(.3, 1, m); for (const j in g.osc.joints) { const v = scale(g.osc.joints[j]!, o); if (/arm|wrist/.test(j)) idleArm[j] = add(idleArm[j] ?? [0, 0, 0], v); else plus(j, v); } }
    }
    for (const [s, a] of [['R', armR], ['L', armL]] as const) for (const j of ['shoulder', 'upperarm', 'forearm', 'wrist'] as const) { plus(`${j}_${s}`, a[j]); const e = idleArm[`${j}_${s}`]; if (e) plus(`${j}_${s}`, e); }

    // gaze: the eyes lead, the head follows
    const rootQ = qeuler(f.rootRot), g = this.gz, headAt = add([0, 1.47, .03], pelvis), d = sub(qrot(qconj(rootQ), sub(inp.camera, f.rootPos)), headAt);
    let ty = 0, tp = 0; for (const k of ['pelvis', 'spine', 'chest']) { ty += J[k]?.[1] ?? 0; tp += J[k]?.[0] ?? 0; }
    let yaw = Math.atan2(d[0], d[2]) / D2R, pitch = -Math.atan2(d[1], Math.hypot(d[0], d[2])) / D2R; const reach = 1 - ease((Math.abs(yaw) - 95) / 35); yaw = clamp(yaw, -100, 100) * reach; pitch *= reach;
    g.next -= dt; if (g.next <= 0) { const thinking = this.conversation === 'thinking'; if (g.away > 0) { g.away = 0; g.next = this.conversation === 'listening' ? 6 + this.rand() * 4 : 3.5 + this.rand() * 4.5; } else { g.away = 1; g.next = thinking ? 1.8 : .7 + this.rand() * 1.1; g.ay = (this.rand() < .5 ? -1 : 1) * (9 + this.rand() * 13); g.ap = (this.rand() - .45) * 14; } }
    const away = this.conversation === 'listening' ? g.away * .35 : g.away; const tw = c.thinking, tv = TH.v;
    const gy = yaw + lerp(away * g.ay, [18, -20, 14][tv]!, tw), gp = pitch + lerp(away * g.ap, [-15, 11, -17][tv]!, tw);
    g.sn -= dt; if (g.sn <= 0) { g.sn = .35 + this.rand() * 1.3; g.sx = (this.rand() - .5) * 1.8; g.sy = (this.rand() - .5) * 1.2; }
    const hy = clamp((gy - ty) * .82, -58, 58) * f.gaze, hp = clamp((gp - tp) * .75, -38, 30) * f.gaze; g.hy = damp(g.hy, hy, .24, dt); g.hp = damp(g.hp, hp, .26, dt);
    plus('neck', [g.hp * .35, g.hy * .38, 0]); plus('head', [g.hp * .65, g.hy * .62, 0]);
    const ey = clamp(gy - ty - g.hy, -24, 24) * f.gaze, ep = clamp(gp - tp - g.hp, -16, 18) * f.gaze; g.yaw = damp(g.yaw, ey, .045, dt); g.pitch = damp(g.pitch, ep, .045, dt);
    const eyeQ = qeuler([g.pitch + g.sy, g.yaw + g.sx, 0]); face(g.pitch > 0 ? { eyeLookDownL: g.pitch / 22, eyeLookDownR: g.pitch / 22 } : { eyeLookUpL: -g.pitch / 20, eyeLookUpR: -g.pitch / 20 });

    // blink
    const B = this.blink; B.t += dt; if (B.t > B.next) { B.t = 0; B.next = B.again ? .24 : 2.8 + this.rand() * 2.4; B.again = !B.again && this.rand() < .13; if (B.again) B.next = .24; }
    const bl = B.t < .07 ? ease(B.t / .07) : B.t < .11 ? 1 : 1 - ease((B.t - .11) / .13), shut = Math.max(bl, f.eyesShut);
    for (const s of ['L', 'R']) { const k = 'eyeBlink' + s; M[k] = Math.max(M[k] ?? 0, shut); for (const o of ['eyeWide', 'eyeLookUp', 'eyeLookDown', 'eyeSquint']) if (M[o + s]) M[o + s] = M[o + s]! * (1 - shut); }

    // speech owns the mouth while audio plays
    const s = inp.speech; const talking = !!s && this.conversation === 'speaking'; this.speechW = damp(this.speechW, talking ? 1 : 0, talking ? .03 : .06, dt);
    if (talking) this.mouth = s!.seg.visemes.length ? sampleMouth(s!.seg.visemes, s!.time) : volumeMouth(s!.level);
    const speechMouth = this.conversation === 'speaking' ? this.speechW : this.speechW * (this.conversation === 'idle' ? 1 : 0);
    if (speechMouth > .001) {
      for (const k in M) if (/^(jaw|mouth)/.test(k)) M[k] = M[k]! * lerp(1, /Smile|Frown/.test(k) ? .55 : .15, speechMouth);
      const loud = 1 + (energy - 1) * .25; face(this.mouth, speechMouth * (this.mouth.mouthRollUpper && !this.mouth.jawOpen ? 1 : loud));
    }
    for (const k in this.overrides.morphs) M[k] = this.overrides.morphs[k]!;
    for (const k in this.overrides.joints) J[k] = this.overrides.joints[k]!;
    for (const k in M) M[k] = clamp(M[k]!);

    // legs: solved from planted feet
    const joints = new Map<string, Q>(); for (const k in J) joints.set(k, qeuler(J[k]!));
    const pq = joints.get('pelvis') ?? [0, 0, 0, 1], pp = add(PELVIS, pelvis);
    this.leg(joints, 'R', -1, pq, pp, f.footR); this.leg(joints, 'L', 1, pq, pp, f.footL);
    if (f.onR) this.reach(joints, 'R', -1, pq, pp, f.onR); if (f.onL) this.reach(joints, 'L', 1, pq, pp, f.onL);
    joints.set('eye_R', eyeQ); joints.set('eye_L', eyeQ);
    for (const [side, h] of [['R', handR], ['L', handL]] as const) h.forEach((deg, i) => { for (let n = 1; n <= 3; n++) joints.set(`finger_${side}_${i + 1}_${n}`, qaxis(FINGER[side], deg * (i === 0 ? [.5, .8, .8] : [1, 1.05, .7])[n - 1]! * D2R)); });
    for (const k in this.overrides.joints) joints.set(k, qeuler(this.overrides.joints[k]!));
    return { rootPos: f.rootPos, rootQ, pelvis, joints, morphs: M, dent: f.dent, lounge: f.lounge, crate: f.crate, floorSpeed: f.floorSpeed, heading: f.rootRot[1], speechMouth };
  }
  /** Two-bone IK in root space, so a planted foot never slides. */
  private leg(out: Map<string, Q>, side: 'R' | 'L', s: number, pq: Q, pp: V3, foot: Foot) {
    const fq = qeuler([foot.pitch, foot.yaw, foot.roll ?? 0]); foot = { ...foot, pos: [foot.pos[0], Math.max(foot.pos[1], soleDrop(side, fq, foot.pitch)), foot.pos[2]] }; // the boot rests on the floor, never in it
    const kneeOff = mx(KNEE, s), ankOff = mx(ANK, s), l1 = len(kneeOff), l2 = len(ankOff), hip = add(pp, qrot(pq, mx(HIP, s)));
    let to = sub(foot.pos, hip); const max = (l1 + l2) * .999, soft = .005, raw = len(to), knee0 = max - soft; const dist = raw > knee0 ? knee0 + soft * (1 - Math.exp(-(raw - knee0) / soft)) : Math.max(raw, .2); /* eases into a straight leg instead of snapping */ to = norm(to);
    const yaw = foot.yaw * D2R, pole: V3 = foot.pole ?? [Math.sin(yaw) * .7 + s * .06, 0, Math.cos(yaw)]; let fwd = sub(pole, scale(to, dot(pole, to))); if (len(fwd) < .15) fwd = add(fwd, [0, .5, 0]); fwd = norm(sub(fwd, scale(to, dot(fwd, to))));
    const ca = clamp((l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist), -1, 1), sa = Math.sqrt(1 - ca * ca), knee = add(hip, scale(add(scale(to, ca), scale(fwd, sa)), l1)), ank = add(hip, scale(to, dist));
    const frame = (rest: V3, dir: V3): Q => { const mk = (u: V3, z: V3): Q => { const y = scale(u, -1), zz = norm(sub(z, scale(y, dot(z, y)))); return qframe(cross(y, zz), y, zz); }; return qmul(mk(dir, add(fwd, scale(to, -1e-3))), qconj(mk(norm(rest), [0, 0, 1]))); };
    const tq = frame(kneeOff, norm(sub(knee, hip))), sq = frame(ankOff, norm(sub(ank, knee)));
    out.set('thigh_' + side, qmul(qconj(pq), tq)); out.set('shin_' + side, qmul(qconj(tq), sq)); out.set('ankle_' + side, qmul(qconj(sq), fq)); out.set('boot_toe_' + side, qaxis([1, 0, 0], -toeBend(foot.pitch) * D2R));
  }
  /** Two-bone IK that lays a palm on a surface. */
  private reach(out: Map<string, Q>, side: 'R' | 'L', s: number, pq: Q, pp: V3, r: Rest) {
    if (r.w < .002) return; const at = (k: string): Q => out.get(k) ?? [0, 0, 0, 1], sq = qmul(pq, at('spine')), cq = qmul(sq, at('chest')), hq = qmul(cq, at('shoulder_' + side));
    const sh = add(add(add(add(pp, qrot(pq, ARM.spine)), qrot(sq, ARM.chest)), qrot(cq, mx(ARM.shoulder, s))), qrot(hq, mx(ARM.upper, s)));
    const pair = (n: V3, d: V3): Q => { const y = norm(d), z = norm(sub(n, scale(y, dot(n, y)))); return qframe(cross(y, z), y, z); };
    const palm = qmul(pair(r.palm, r.fingers), qconj(pair(mx(ARM.palm, s), mx(ARM.fingers, s)))), wr = sub(r.pos, qrot(palm, scale(mx(ARM.fingers, s), .05)));
    const a = mx(ARM.elbow, s), b = mx(ARM.wrist, s), l1 = len(a), l2 = len(b), to = sub(wr, sh), D = clamp(len(to), .12, (l1 + l2) * .995), t = norm(to), fwd = norm(sub(r.elbow, scale(t, dot(r.elbow, t))));
    const ca = clamp((l1 * l1 + D * D - l2 * l2) / (2 * l1 * D), -1, 1), el = scale(add(scale(t, ca), scale(fwd, Math.sqrt(1 - ca * ca))), l1), lo = sub(scale(t, D), el), hinge = norm(cross(el, lo)), h0 = norm(cross(a, b));
    const uq = qmul(pair(hinge, el), qconj(pair(h0, a))), fq0 = qmul(pair(hinge, lo), qconj(pair(h0, b)));
    // share the palm's twist between forearm and wrist, as the two forearm bones do
    const rel = qmul(qconj(fq0), palm), ax = norm(b), tw = 2 * Math.atan2(rel[0] * ax[0] + rel[1] * ax[1] + rel[2] * ax[2], rel[3]), fq = qmul(fq0, qaxis(ax, (tw > Math.PI ? tw - 2 * Math.PI : tw < -Math.PI ? tw + 2 * Math.PI : tw) * .6));
    const set = (k: string, q: Q) => out.set(k, qslerp(at(k), q, r.w)); set('upperarm_' + side, qmul(qconj(hq), uq)); set('forearm_' + side, qmul(qconj(uq), fq)); set('wrist_' + side, qmul(qconj(fq), palm));
  }
  /** Rest ankle height, for tests. */
  static readonly ankle = ANKLE;
}
