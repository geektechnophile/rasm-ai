export type V3 = [number, number, number];
export type Q = [number, number, number, number];
export const D2R = Math.PI / 180;
export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
export const ease = (t: number) => { const c = clamp(t); return c * c * (3 - 2 * c); };
/** Frame-rate independent smoothing. `tau` is the time constant in seconds. */
export const damp = (a: number, b: number, tau: number, dt: number) => b + (a - b) * Math.exp(-dt / Math.max(tau, 1e-4));
export const lerp3 = (a: V3, b: V3, t: number): V3 => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];

export function rng(seed: number) {
  let s = seed >>> 0;
  return () => { s = (s + 0x6d2b79f5) >>> 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
/** Smooth non-repeating noise in [-1, 1]. */
export const drift = (t: number, k: number) => (Math.sin(t * 0.73 + k * 1.7) + Math.sin(t * 0.437 + k * 4.1) + Math.sin(t * 0.211 + k * 7.3)) / 3;

export const qmul = (a: Q, b: Q): Q => [
  a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
  a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
  a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
  a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
export const qconj = (q: Q): Q => [-q[0], -q[1], -q[2], q[3]];
export const qaxis = (ax: V3, rad: number): Q => { const s = Math.sin(rad / 2); return [ax[0] * s, ax[1] * s, ax[2] * s, Math.cos(rad / 2)]; };
/** Euler degrees, order XYZ (the same meaning as three.js 'XYZ'). */
export const qeuler = (e: V3): Q => qmul(qmul(qaxis([1, 0, 0], e[0] * D2R), qaxis([0, 1, 0], e[1] * D2R)), qaxis([0, 0, 1], e[2] * D2R));
export const qrot = (q: Q, v: V3): V3 => {
  const [x, y, z, w] = q, tx = 2 * (y * v[2] - z * v[1]), ty = 2 * (z * v[0] - x * v[2]), tz = 2 * (x * v[1] - y * v[0]);
  return [v[0] + w * tx + y * tz - z * ty, v[1] + w * ty + z * tx - x * tz, v[2] + w * tz + x * ty - y * tx];
};
export const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
export const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const len = (a: V3) => Math.sqrt(dot(a, a));
export const norm = (a: V3): V3 => { const l = len(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
export const scale = (a: V3, s: number): V3 => [a[0] * s, a[1] * s, a[2] * s];
/** Rotation from an orthonormal frame given as columns. */
export function qframe(x: V3, y: V3, z: V3): Q {
  const t = x[0] + y[1] + z[2]; let q: Q;
  if (t > 0) { const s = Math.sqrt(t + 1) * 2; q = [(y[2] - z[1]) / s, (z[0] - x[2]) / s, (x[1] - y[0]) / s, s / 4]; }
  else if (x[0] > y[1] && x[0] > z[2]) { const s = Math.sqrt(1 + x[0] - y[1] - z[2]) * 2; q = [s / 4, (y[0] + x[1]) / s, (z[0] + x[2]) / s, (y[2] - z[1]) / s]; }
  else if (y[1] > z[2]) { const s = Math.sqrt(1 + y[1] - x[0] - z[2]) * 2; q = [(y[0] + x[1]) / s, s / 4, (z[1] + y[2]) / s, (z[0] - x[2]) / s]; }
  else { const s = Math.sqrt(1 + z[2] - x[0] - y[1]) * 2; q = [(z[0] + x[2]) / s, (z[1] + y[2]) / s, s / 4, (x[1] - y[0]) / s]; }
  const l = Math.hypot(...q); return [q[0] / l, q[1] / l, q[2] / l, q[3] / l];
}
export const qslerp = (a: Q, b: Q, t: number): Q => {
  let c = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]; const s = c < 0 ? -1 : 1; c *= s; let p = 1 - t, q = t * s;
  if (c < .9995) { const w = Math.acos(c), k = Math.sin(w); p = Math.sin((1 - t) * w) / k; q = Math.sin(t * w) / k * s; }
  const r: Q = [a[0] * p + b[0] * q, a[1] * p + b[1] * q, a[2] * p + b[2] * q, a[3] * p + b[3] * q], l = Math.hypot(...r); return [r[0] / l, r[1] / l, r[2] / l, r[3] / l];
};
/** Inverse of qeuler: Euler degrees, order XYZ. */
export const toEuler = (q: Q): V3 => {
  const [x, y, z, w] = q, m13 = 2 * (x * z + w * y), s = clamp(m13, -1, 1), b = Math.asin(s) / D2R;
  if (Math.abs(s) > .99999) return [Math.atan2(2 * (y * z + w * x), 1 - 2 * (x * x + z * z)) / D2R, b, 0];
  return [Math.atan2(-2 * (y * z - w * x), 1 - 2 * (x * x + y * y)) / D2R, b, Math.atan2(-2 * (x * y - w * z), 1 - 2 * (y * y + z * z)) / D2R];
};
/** Shortest-path blend between two Euler rotations. */
export const mixRot = (a: V3, b: V3, t: number): V3 => (a === b || (a[0] === b[0] && a[1] === b[1] && a[2] === b[2]) ? a : toEuler(qslerp(qeuler(a), qeuler(b), t)));
