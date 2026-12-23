import { useEffect, useRef } from 'react';
import type { AvatarController } from '../core/controller';
import faces from './faces.json';
const IDX = faces.index as Record<string, number>;
/** Picks a pre-rendered face from the same engine that drives the 3D model. */
export function faceKey(m: Record<string, number>, emotion: string, conversation: string, posture: string): string {
  if (posture === 'sleeping') return 'sleep';
  if (conversation === 'speaking') { const j = m.jawOpen ?? 0; if ((m.mouthPucker ?? 0) > .35) return 'pucker'; if ((m.mouthFunnel ?? 0) > .3) return 'round'; if ((m.mouthRollLower ?? 0) > .3) return j > .04 ? 'teeth' : emotion === 'neutral' ? 'seal' : `${emotion}.rest`; return `${emotion}.${j > .36 ? 'open' : j > .13 ? 'mid' : 'rest'}`; }
  if ((m.eyeBlinkL ?? 0) > .55 && emotion !== 'laughing') return 'blink';
  return conversation === 'thinking' ? 'thinking' : conversation === 'listening' ? 'listening' : `${emotion}.rest`;
}
export function FaceSprite({ ctl, fps = 20, onReady, onError }: { ctl: AvatarController; fps?: number; onReady?(): void; onError?(): void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current!, g = c.getContext('2d')!, img = new Image(); let raf = 0, last = performance.now(), key = '', prev = '', mix = 1, stop = false;
    img.onload = () => { onReady?.(); }; img.onerror = () => onError?.(); img.src = 'models/faces.webp'; const z = () => img.naturalWidth / faces.cols;
    const cell = (k: string, a: number) => { const i = IDX[k] ?? 0, s = z(); g.globalAlpha = a; g.drawImage(img, (i % faces.cols) * s, Math.floor(i / faces.cols) * s, s, s, 0, 0, c.width, c.height); };
    const loop = (t: number) => { if (stop) return; raf = requestAnimationFrame(loop); if (t - last < 1000 / fps - 2) return; const dt = Math.min(.1, (t - last) / 1000); last = t; const p = ctl.update(dt, [0, 1.47, 2]), v = ctl.getView(); if (!img.complete || !img.naturalWidth) return; const k = faceKey(p.morphs, v.emotion, v.conversation, ctl.engine.posture); if (k !== key) { prev = key; key = k; mix = 0; } mix = Math.min(1, mix + dt / .09); const w = Math.round(c.clientWidth * Math.min(2, devicePixelRatio)); if (w && c.width !== w) { c.width = c.height = w; } if (prev && mix < 1) cell(prev, 1); cell(key, mix); g.globalAlpha = 1; };
    raf = requestAnimationFrame(loop); return () => { stop = true; cancelAnimationFrame(raf); };
  }, [ctl, fps]); // eslint-disable-line react-hooks/exhaustive-deps
  return <canvas ref={ref} className="face" width={300} height={300} aria-hidden />;
}
