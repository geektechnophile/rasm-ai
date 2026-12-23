import type { Viseme } from './protocol';
import { clamp, ease } from './math';
export type Morphs = Record<string, number>;
const both = (n: string, v: number): Morphs => ({ [n + 'L']: v, [n + 'R']: v });
/** Mouth shape per viseme, in ARKit-style names. jawOpen 1.0 is about 32 degrees. */
export const SHAPES: Record<Viseme, Morphs> = {
  sil: {},
  MBP: { mouthClose: 0, mouthRollLower: .35, mouthRollUpper: .3, ...both('mouthPress', .35) },
  FV: { jawOpen: .10, mouthRollLower: .55, ...both('mouthUpperUp', .28) },
  TH: { jawOpen: .20, tongueOut: .55, ...both('mouthLowerDown', .2) },
  DD: { jawOpen: .17, ...both('mouthLowerDown', .18), ...both('mouthStretch', .1) },
  SS: { jawOpen: .07, ...both('mouthLowerDown', .28), ...both('mouthUpperUp', .15), ...both('mouthStretch', .22) },
  SH: { jawOpen: .13, mouthFunnel: .5, ...both('mouthLowerDown', .15) },
  KK: { jawOpen: .24, ...both('mouthLowerDown', .12) },
  RR: { jawOpen: .19, mouthFunnel: .32, mouthPucker: .15 },
  EE: { jawOpen: .22, ...both('mouthStretch', .3), ...both('mouthSmile', .2), ...both('mouthLowerDown', .2) },
  EH: { jawOpen: .42, ...both('mouthStretch', .15), ...both('mouthLowerDown', .15) },
  AA: { jawOpen: .68, ...both('mouthLowerDown', .15) },
  OH: { jawOpen: .46, mouthFunnel: .55 },
  UU: { jawOpen: .20, mouthPucker: .7, mouthFunnel: .15 },
};
export type Timeline = [Viseme, number, number][];
/** A mouth needs a moment to arrive, so shapes are read slightly ahead of the sound. */
export const LOOKAHEAD = 0.05;
const KERNEL: [number, number][] = [[-0.05, .1], [-0.025, .22], [0, .36], [0.025, .22], [0.05, .1]];

function at(tl: Timeline, t: number): Viseme {
  let lo = 0, hi = tl.length - 1;
  while (lo <= hi) { const m = (lo + hi) >> 1, s = tl[m]!; if (t < s[1]) hi = m - 1; else if (t >= s[2]) lo = m + 1; else return s[0]; }
  return 'sil';
}
/** 0..1: how firmly the lips must be sealed at time t. Bilabials are held for at least 70 ms. */
export function closure(tl: Timeline, t: number): number {
  let c = 0;
  for (const [v, a, b] of tl) {
    if (a > t + .2) break;
    if (v !== 'MBP') continue;
    const mid = (a + b) / 2, half = Math.max((b - a) / 2, .035), d = Math.abs(t - mid) - half;
    c = Math.max(c, 1 - ease(d / .045));
  }
  return clamp(c);
}
/** Pure function of audio time, so it can never drift from the sound. */
export function sampleMouth(tl: Timeline, audioTime: number): Morphs {
  const t = audioTime + LOOKAHEAD, out: Morphs = {};
  for (const [o, w] of KERNEL) { const s = SHAPES[at(tl, t + o)]; for (const k in s) out[k] = (out[k] ?? 0) + s[k]! * w; }
  const c = closure(tl, audioTime + .012);
  if (c > 0) {
    for (const k in out) if (k !== 'mouthRollLower' && k !== 'mouthRollUpper') out[k] = out[k]! * (1 - c);
    for (const k in SHAPES.MBP) out[k] = Math.max(out[k] ?? 0, SHAPES.MBP[k]! * c);
  }
  return out;
}
/** Used when a backend supplies no timings. */
export const volumeMouth = (level: number): Morphs => ({ jawOpen: clamp(level * 1.6, 0, .6), mouthFunnel: clamp(level * .5, 0, .3) });
