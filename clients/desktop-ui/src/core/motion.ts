import { add, clamp, D2R, qaxis, qrot, sub, toEuler, type Q, type V3 } from './math';
import DATA from './motion.json';

/** Recorded human motion, retargeted by tools/motion/retarget.py. All positions in metres, rotations relative to the parent joint. */
interface Clip { n: number; pelvis: V3[]; q: Record<string, Q[]>; foot: Record<'R' | 'L', V3[]>; pole: Record<'R' | 'L', V3[]>; fq: Record<'R' | 'L', Q[]> }
export type ClipName = 'walk' | 'sitDown' | 'standUp' | 'getUp';
const CLIPS = DATA as unknown as Record<ClipName, Clip> & { fps: number; walk: Clip & { cycle: number; stride: number } };
export const WALK = { cycle: CLIPS.walk.cycle, stride: CLIPS.walk.stride };
export const clipSeconds = (c: ClipName) => (CLIPS[c].n - 1) / CLIPS.fps;
export interface Sample { pelvis: V3; body: Record<string, V3>; arm: Record<'R' | 'L', { upperarm: V3; forearm: V3 }>; foot: Record<'R' | 'L', { pos: V3; rot: V3; pole: V3 }> }

/** Smooth curve through four neighbouring values: no kink in speed where one recorded pose hands over to the next. */
const curve = (p: number[], a: number[], b: number[], n: number[], t: number, flip: boolean): number[] => {
  const sg = (q: number[]) => (flip && q.reduce((x, v, i) => x + v * a[i]!, 0) < 0 ? -1 : 1), sp = sg(p), sb = sg(b), sn = sg(n);
  return a.map((v, i) => { const P = p[i]! * sp, B = b[i]! * sb, N = n[i]! * sn; return v + .5 * t * (B - P + t * (2 * P - 5 * v + 4 * B - N + t * (3 * (v - B) + N - P))); });
};
/** u = 0..1 through the clip, or the phase of a looping one. */
export function sampleClip(name: ClipName, u: number, loop = false): Sample {
  const c = CLIPS[name], x = loop ? (u - Math.floor(u)) * c.n : clamp(u) * (c.n - 1), i = Math.min(Math.floor(x), c.n - 1), t = x - i;
  const at = (k: number) => (loop ? (k + c.n) % c.n : Math.max(0, Math.min(k, c.n - 1))), h = at(i - 1), j = at(i + 1), k = at(i + 2);
  const v = (a: V3[]) => curve(a[h]!, a[i]!, a[j]!, a[k]!, t, false) as V3, r = (a: Q[]) => { const q = curve(a[h]!, a[i]!, a[j]!, a[k]!, t, true), l = Math.hypot(...q); return toEuler(q.map(e => e / l) as Q); };
  const side = (s: 'R' | 'L') => ({ pos: v(c.foot[s]), rot: r(c.fq[s]), pole: v(c.pole[s]) });
  return {
    pelvis: v(c.pelvis), body: { pelvis: r(c.q.pelvis!), spine: r(c.q.spine!), chest: r(c.q.chest!), neck: r(c.q.neck!), head: r(c.q.head!) },
    arm: { R: { upperarm: r(c.q.upperarm_R!), forearm: r(c.q.forearm_R!) }, L: { upperarm: r(c.q.upperarm_L!), forearm: r(c.q.forearm_L!) } }, foot: { R: side('R'), L: side('L') },
  };
}
export const shift = (s: Sample, d: V3): Sample => ({ ...s, pelvis: add(s.pelvis, d), foot: { R: { ...s.foot.R, pos: add(s.foot.R.pos, d) }, L: { ...s.foot.L, pos: add(s.foot.L.pos, d) } } });

const SOLE = (DATA as unknown as { sole: [number, number, number, number][] }).sole, TOE: V3 = [.013, -.1041, .0878];
/** How far the sole flexes at the ball of the foot, degrees. Same formula as bend() in tools/motion/retarget.py. */
export const toeBend = (pitch: number) => (pitch > 0 ? 28 * Math.tanh(pitch * pitch / (pitch + 4) / 28) : 0);
/** Points on the outline of the sole, measured from the ankle, for one foot rotation. */
export function solePoints(side: 'R' | 'L', q: Q, pitch: number): V3[] {
  const s = side === 'R' ? -1 : 1, b = qaxis([1, 0, 0], -toeBend(pitch) * D2R);
  return SOLE.map(([x, y, z, w]) => { const p: V3 = [x, y, z], t = add(TOE, qrot(b, sub(p, TOE))); return qrot(q, [s * (x + (t[0] - x) * w), y + (t[1] - y) * w, z + (t[2] - z) * w]); });
}
/** Height the ankle needs so that no part of the boot is below the floor. */
export const soleDrop = (side: 'R' | 'L', q: Q, pitch: number): number => -solePoints(side, q, pitch).reduce((m, p) => Math.min(m, p[1]), 0);
