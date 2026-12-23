import type { Posture } from './protocol';
import { drift, ease, lerp, lerp3, mixRot, type V3 } from './math';
import { clipSeconds, sampleClip, shift, WALK, type Sample } from './motion';
import { HANDS, type Hand } from './presets';
import ARMS from './armPoses.json';

export interface Arm { shoulder: V3; upperarm: V3; forearm: V3; wrist: V3 }
/** `pole` is the direction the knee points; without it the knee follows the foot. */
export interface Foot { pos: V3; pitch: number; yaw: number; roll?: number; pole?: V3 }
/** Puts a palm on a surface: position, palm normal, finger direction and which way the elbow points, all in root space. */
export interface Rest { w: number; pos: V3; palm: V3; fingers: V3; elbow: V3 }
export interface Frame {
  onR?: Rest; onL?: Rest; dent: number;
  rootPos: V3; rootRot: V3; pelvis: V3; body: Record<string, V3>;
  footR: Foot; footL: Foot; armR: Arm; armL: Arm; handR: number[]; handL: number[];
  eyesShut: number; lounge: number; crate: number; floorSpeed: number; gaze: number; plant: number;
}
export const ANKLE: V3 = [.124, .141, -0.0325];
const POSES = ARMS as unknown as Record<string, Arm>;
export const armPose = (name: string, side: 'R' | 'L'): Arm => {
  const p = POSES[name === 'rest' && side === 'L' ? 'restGun' : name]; /* the left hand hangs clear of the holster */ if (!p) throw new Error('unknown arm pose ' + name);
  if (side === 'R') return p;
  const m = (v: V3): V3 => [v[0], -v[1], -v[2]];
  return { shoulder: m(p.shoulder), upperarm: m(p.upperarm), forearm: m(p.forearm), wrist: m(p.wrist) };
};
export const mixArm = (a: Arm, b: Arm, t: number): Arm => ({ shoulder: lerp3(a.shoulder, b.shoulder, t), upperarm: lerp3(a.upperarm, b.upperarm, t), forearm: lerp3(a.forearm, b.forearm, t), wrist: lerp3(a.wrist, b.wrist, t) });
export const mixHand = (a: number[], b: number[], t: number) => a.map((v, i) => lerp(v, b[i]!, t));
const pole = (f: Foot): V3 => { if (f.pole) return f.pole; const a = f.yaw * Math.PI / 180; return [Math.sin(a), 0, Math.cos(a)]; };
const mixFoot = (a: Foot, b: Foot, t: number): Foot => { const r = mixRot([a.pitch, a.yaw, a.roll ?? 0], [b.pitch, b.yaw, b.roll ?? 0], t); return { pos: lerp3(a.pos, b.pos, t), pitch: r[0], yaw: r[1], roll: r[2], pole: a.pole || b.pole ? lerp3(pole(a), pole(b), t) : undefined }; };
const turnArm = (a: Arm, b: Arm, t: number): Arm => ({ shoulder: lerp3(a.shoulder, b.shoulder, t), upperarm: mixRot(a.upperarm, b.upperarm, t), forearm: mixRot(a.forearm, b.forearm, t), wrist: mixRot(a.wrist, b.wrist, t) });

const mixRest = (a: Rest | undefined, b: Rest | undefined, t: number): Rest | undefined => (a && b ? { w: lerp(a.w, b.w, t), pos: lerp3(a.pos, b.pos, t), palm: lerp3(a.palm, b.palm, t), fingers: lerp3(a.fingers, b.fingers, t), elbow: lerp3(a.elbow, b.elbow, t) } : a ? { ...a, w: a.w * (1 - t) } : b ? { ...b, w: b.w * t } : undefined);
export function mixFrame(a: Frame, b: Frame, t: number): Frame {
  if (t <= 0) return a; if (t >= 1) return b;
  const body: Record<string, V3> = {}; const z: V3 = [0, 0, 0];
  for (const k of new Set([...Object.keys(a.body), ...Object.keys(b.body)])) body[k] = mixRot(a.body[k] ?? z, b.body[k] ?? z, t);
  const n = (k: 'eyesShut' | 'lounge' | 'crate' | 'floorSpeed' | 'gaze' | 'plant' | 'dent') => lerp(a[k], b[k], t);
  return {
    rootPos: lerp3(a.rootPos, b.rootPos, t), rootRot: mixRot(a.rootRot, b.rootRot, t),
    pelvis: lerp3(a.pelvis, b.pelvis, t), body, footR: mixFoot(a.footR, b.footR, t), footL: mixFoot(a.footL, b.footL, t),
    armR: turnArm(a.armR, b.armR, t), armL: turnArm(a.armL, b.armL, t), handR: mixHand(a.handR, b.handR, t), handL: mixHand(a.handL, b.handL, t),
    eyesShut: n('eyesShut'), lounge: n('lounge'), crate: n('crate'), floorSpeed: n('floorSpeed'), gaze: n('gaze'), plant: n('plant'), dent: n('dent'), onR: mixRest(a.onR, b.onR, t), onL: mixRest(a.onL, b.onL, t),
  };
}
const foot = (side: 'R' | 'L', dx = 0, dz = 0, yaw = 0, dy = 0, pitch = 0): Foot => { const s = side === 'R' ? -1 : 1; return { pos: [s * (ANKLE[0] + dx), ANKLE[1] + dy, ANKLE[2] + dz], pitch, yaw: s * yaw }; };
const hand = (h: Hand) => HANDS[h] as unknown as number[];
const base = (): Frame => ({
  rootPos: [0, 0, 0], rootRot: [0, 0, 0], pelvis: [0, -.008, 0], body: {}, footR: foot('R'), footL: foot('L'),
  armR: armPose('rest', 'R'), armL: armPose('rest', 'L'), handR: hand('relaxed'), handL: hand('relaxed'),
  eyesShut: 0, lounge: 0, crate: 0, floorSpeed: 0, gaze: 1, plant: 1, dent: 0,
});
/** Weight on one hip. s = +1 puts it on the character's left leg. */
function contrapposto(s: number, k = 1): Frame {
  const f = base(); f.pelvis = [s * .034 * k, -.014, 0];
  f.body = { pelvis: [0, s * 4 * k, s * 3.2 * k], spine: [0, -s * 2 * k, -s * 3.4 * k], chest: [0, -s * 3 * k, -s * 1.8 * k], neck: [0, 0, s * 1.2 * k], head: [0, 0, s * 1.2 * k] };
  const free = s > 0 ? 'R' : 'L'; f[free === 'R' ? 'footR' : 'footL'] = foot(free, .015, .055, 13); f[free === 'R' ? 'footL' : 'footR'] = foot(free === 'R' ? 'L' : 'R', -.01, 0, 5);
  return f;
}
const RELAXED = (): Frame => { const f = contrapposto(1, .55); f.armR = armPose('hip', 'R'); f.handR = hand('grip'); return f; };
const STANDING = [contrapposto(1), contrapposto(-1), contrapposto(.25), RELAXED()];
export const STANDING_COUNT = STANDING.length;

/** Runway walk. It starts and stops when one leg carries her and the other passes it, the moment closest to standing. */
const WALK_START = .29; export const WALK_SPEED = WALK.stride / WALK.cycle;
const walkPhase = (clock: number) => clock / WALK.cycle + WALK_START;
export const walkCanStop = (clock: number) => { const x = (walkPhase(clock) - WALK_START) * 2; return x - Math.floor(x) < .12; };
/** Lays a sample of recorded motion over a posture frame. */
function acted(f: Frame, s: Sample): Frame {
  f.pelvis = s.pelvis; f.body = s.body; const ft = (k: 'R' | 'L'): Foot => { const x = s.foot[k]; return { pos: x.pos, pitch: x.rot[0], yaw: x.rot[1], roll: x.rot[2], pole: x.pole }; };
  f.footR = ft('R'); f.footL = ft('L'); const arm = (k: 'R' | 'L'): Arm => ({ shoulder: [0, 0, 0], upperarm: s.arm[k].upperarm, forearm: s.arm[k].forearm, wrist: [0, 0, 0] }); f.armR = arm('R'); f.armL = arm('L'); return f;
}
export const LOUNGE_TOP = .42, LOUNGE_Z = -.53, CRATE_TOP = .985;
/** Where the hips go: on the front of the seat, and on the middle of the bed. */
const SEAT: V3 = [0, 0, -.38], BED: V3 = [-.08, LOUNGE_TOP, LOUNGE_Z + .005];
const seated = (): Frame => { const f = acted(base(), shift(sampleClip('sitDown', 1), SEAT)); f.lounge = 1; f.armR = armPose('thigh', 'R'); f.armL = armPose('thigh', 'L'); f.footR.pos = [-.095, ANKLE[1], f.footR.pos[2]]; f.footL.pos = [.105, ANKLE[1], f.footL.pos[2] + .02]; return f; };
/** Hands on the mattress: pushing up beside the pillow, and lying loose in front of the chest, clear of the pillow. */
const PUSH: Rest = { w: 1, pos: [-.44, LOUNGE_TOP + .052, -.36], palm: [0, -1, 0], fingers: [-.75, 0, .65], elbow: [-.35, .1, -.9] };
/** Halfway down: the hand rolls onto its edge while the elbow comes in towards the hip. */
const ROLL_R: Rest = { w: 1, pos: [-.45, LOUNGE_TOP + .056, -.30], palm: [.65, .1, .75], fingers: [-.75, .02, .6], elbow: [.75, 0, -.65] };
const LOOSE_R: Rest = { w: 1, pos: [-.445, LOUNGE_TOP + .036, -.245], palm: [.25, .95, .1], fingers: [-.75, .05, .5], elbow: [1, .12, .1] };
const LOOSE_L: Rest = { w: 1, pos: [-.27, LOUNGE_TOP + .05, -.265], palm: [0, -1, 0], fingers: [-.55, .06, .8], elbow: [.5, .8, .3] };
/** On her right side. u = 0 lying still, larger values follow the recording as she pushes herself up. */
function onBed(u: number): Frame {
  const f = acted(base(), shift(sampleClip('getUp', u), BED)); f.lounge = 1; f.gaze = 0; f.plant = 0;
  // the recording was made on a hard floor in socks: settle the boots onto the mattress, one on the other
  f.footR.pos = [f.footR.pos[0], LOUNGE_TOP + .072, f.footR.pos[2]]; f.footL.pos = [f.footL.pos[0], LOUNGE_TOP + .185, f.footL.pos[2] + .01]; return f;
}
const asleep = (): Frame => { const f = onBed(0); f.eyesShut = 1; f.dent = 1; f.onR = LOOSE_R; f.onL = LOOSE_L; f.body = { ...f.body, neck: [6, 4, -5], head: [7, 6, -4] }; return f; };
const ramp = (x: number, a: number, b: number) => ease((x - a) / (b - a));
/** p = 0 sitting on the edge, 1 asleep: weight onto the right hand, down on the side, legs follow. */
function lieDown(p: number): Frame {
  const sit = seated(), end = asleep(), rec = onBed(.79 * (1 - ramp(p, .12, .86))); rec.pelvis = [rec.pelvis[0], lerp(sit.pelvis[1], end.pelvis[1], ramp(p, .3, .8)), rec.pelvis[2]];
  const f = mixFrame(sit, rec, ramp(p, 0, .4)); f.body.pelvis = mixRot(sit.body.pelvis!, rec.body.pelvis!, ramp(p, .08, .56));
  for (const [k, a] of [['footR', .2], ['footL', .28]] as const) { const w = ramp(p, a, a + .46), q = mixFoot(sit[k], rec[k], w); f[k] = { ...q, pos: [q.pos[0], q.pos[1] + .13 * Math.sin(Math.PI * w), q.pos[2] + .13 * Math.sin(Math.PI * w)] }; }
  const w = ramp(p, .27, .47), h = ramp(p, .55, .9); for (const k of ['neck', 'head']) f.body[k] = mixRot(f.body[k]!, end.body[k]!, h);
  f.onR = mixRest(mixRest({ ...PUSH, w: ramp(p, .02, .24) }, ROLL_R, ramp(p, .30, .58)), LOOSE_R, ramp(p, .54, .84)); f.onL = { ...LOOSE_L, w }; f.dent = ramp(p, .62, .88); f.eyesShut = ramp(p, .55, .9); f.gaze = 1 - ramp(p, 0, .5); f.plant = 1 - ramp(p, .1, .5); return f;
}
/** Recorded changes between two postures. Anything not listed is a plain blend. */
export interface Move { time: number; at(t: number, from: Frame, to: Frame): Frame }
const around = (name: 'sitDown' | 'standUp', lead: number, tail: number): Move => { const time = clipSeconds(name); return { time, at: (t, from, to) => {
  const f = acted(base(), shift(sampleClip(name, t / time), SEAT)); f.lounge = 1; const a = ease(t / lead), b = ease((t - time + tail) / tail); f.gaze = 1;
  const g = mixFrame(mixFrame(from, f, a), to, b); g.lounge = lerp(from.lounge, to.lounge, ramp(t / time, name === 'sitDown' ? 0 : .6, name === 'sitDown' ? .4 : 1)); g.crate = lerp(from.crate, to.crate, ease(t / time)); g.floorSpeed = lerp(from.floorSpeed, to.floorSpeed, ease(t / .5)); return g; } }; };
const MOVES: Partial<Record<string, Move>> = {
  'standing>sitting': around('sitDown', .55, .6), 'sitting>standing': around('standUp', .35, .6),
  'sitting>sleeping': { time: 4.2, at: t => lieDown(t / 4.2) }, 'sleeping>sitting': { time: 3.6, at: t => lieDown(1 - t / 3.6) },
};
export const moveFor = (from: Posture, to: Posture) => MOVES[`${from}>${to}`];
/** How long self-ending postures last before returning to standing. */
export const AUTO_END: Partial<Record<Posture, number>> = { bending: 4.4, turning: 4.8 };
export const BLEND: Record<Posture, number> = { standing: 1.0, sitting: 1.25, sleeping: 2.0, walking: .75, leaning: 1.0, bending: 1.0, turning: .5 };

/** clock = seconds since this posture began; variant = which standing pose. */
export function postureFrame(p: Posture, clock: number, standing: { a: number; b: number; t: number }, motion: number): Frame {
  switch (p) {
    case 'standing': return mixFrame(STANDING[standing.a]!, STANDING[standing.b]!, ease(standing.t));
    case 'sitting': return seated();
    case 'sleeping': return asleep();
    case 'walking': {
      const f = acted(base(), sampleClip('walk', walkPhase(clock), true)); f.rootRot = [0, 14 * Math.sin(clock * .22) * lerp(.5, 1, motion), 0]; f.floorSpeed = WALK_SPEED; return f;
    }
    case 'leaning': {
      const f = base(); f.pelvis = [-.055, -.022, 0]; f.crate = 1; f.body = { pelvis: [0, 5, -4], spine: [2, -2, 4], chest: [3, -3, 3.5], neck: [0, 0, -2], head: [0, 0, -3] };
      f.footR = foot('R', -.02, 0, 6); f.footL = foot('L', -.09, .12, 14, .0, 0); f.armR = armPose('crate', 'R'); f.handR = hand('relaxed'); f.armL = armPose('hip', 'L'); f.handL = hand('grip'); return f;
    }
    case 'bending': {
      const f = base(); f.pelvis = [0, -.10, -.12]; f.body = { pelvis: [38, 0, 0], spine: [16, 0, 0], chest: [10, 0, 0], neck: [-10, 0, 0], head: [-12, 0, 0] };
      f.footL = foot('L', .02, .06, 8); f.footR = foot('R', .02, -.02, 8); f.armR = armPose('reach', 'R'); f.armL = armPose('reach', 'L'); return f;
    }
    case 'turning': {
      const d = AUTO_END.turning! - .5, u = ease((clock - .25) / (d - .3)), f = base(), st = clock * 2 * Math.PI / .62, on = Math.min(1, clock / .3) * Math.min(1, Math.max(0, (d - clock) / .3));
      f.rootRot = [0, u >= 1 ? 0 : 360 * u, 0]; f.gaze = 1; const lift = (x: number) => Math.max(0, x) * .05 * on;
      f.pelvis = [Math.sin(st) * .02 * on, -.022, 0]; f.footR = foot('R', -.02, 0, 0, lift(Math.sin(st)), 8 * on * Math.max(0, Math.sin(st))); f.footL = foot('L', -.02, 0, 0, lift(-Math.sin(st)), 8 * on * Math.max(0, -Math.sin(st)));
      f.body = { chest: [0, 5 * on, 0] }; return f;
    }
  }
}
/** Breathing, sway and small corrections. Different frequencies keep it from looping visibly. */
export function idleBody(t: number, breathsPerMin: number, amount: number): { body: Record<string, V3>; sway: V3 } {
  const b = Math.sin(t * 2 * Math.PI * breathsPerMin / 60), a = amount;
  return {
    body: {
      spine: [(b * .5 + drift(t * .6, 1) * .8) * a, drift(t * .5, 2) * 1.2 * a, drift(t * .45, 3) * .8 * a], chest: [-b * 1.1, drift(t * .4, 4) * 1.4 * a, 0],
      neck: [b * .4 + drift(t * .7, 5) * 1.0 * a, drift(t * .5, 6) * 1.6 * a, 0], head: [drift(t * .8, 7) * 1.3 * a, drift(t * .6, 8) * 2.0 * a, drift(t * .55, 9) * 2.2 * a],
      shoulder_R: [0, 0, -b * .9], shoulder_L: [0, 0, b * .9], forearm_R: [drift(t * .5, 10) * 2 * a, 0, 0], forearm_L: [drift(t * .5, 11) * 2 * a, 0, 0],
    },
    sway: [drift(t * .5, 12) * .006 * a, 0, drift(t * .43, 13) * .004 * a],
  };
}
