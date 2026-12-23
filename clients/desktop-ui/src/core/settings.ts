import type { Persona, Voice } from './protocol';
import { PERSONAS, VOICES } from './protocol';
export interface Settings {
  volume: number; muted: boolean; captions: boolean; motion: 'full' | 'calm' | 'reduced'; emotion: number;
  quality: 'auto' | 'high' | 'medium' | 'low'; mic: 'hold' | 'handsfree'; sleepMinutes: number; framing: 'auto' | 'face' | 'half' | 'full'; cameraMoves: boolean; keepHistory: boolean;
  persona: Persona;
  voiceId: Voice;
}
export const DEFAULTS: Settings = { volume: .9, muted: false, captions: true, motion: 'full', emotion: 1, quality: 'auto', mic: 'hold', sleepMinutes: 5, framing: 'auto', cameraMoves: true, keepHistory: true, persona: 'jarvis', voiceId: 'en_male_michael' };
export const MOTION: Record<Settings['motion'], number> = { full: 1, calm: .55, reduced: .15 };
/** Stored data can be old or edited by hand, so every field is checked. */
export function readSettings(raw: string | null, reducedMotion: boolean): Settings {
  const d: Settings = { ...DEFAULTS, ...(reducedMotion ? { motion: 'reduced' as const, cameraMoves: false } : {}) }; if (!raw) return d;
  try {
    const o = JSON.parse(raw) as Record<string, unknown>; const n = (k: 'volume' | 'emotion' | 'sleepMinutes', a: number, b: number) => { const v = o[k]; if (typeof v === 'number' && v >= a && v <= b) d[k] = v; };
    n('volume', 0, 1); n('emotion', 0, 1.3); n('sleepMinutes', 0, 60);
    for (const k of ['muted', 'captions', 'cameraMoves', 'keepHistory'] as const) if (typeof o[k] === 'boolean') d[k] = o[k];
    if (['full', 'calm', 'reduced'].includes(o.motion as string)) d.motion = o.motion as Settings['motion'];
    if (['auto', 'high', 'medium', 'low'].includes(o.quality as string)) d.quality = o.quality as Settings['quality'];
    if (['hold', 'handsfree'].includes(o.mic as string)) d.mic = o.mic as Settings['mic'];
    if (['auto', 'face', 'half', 'full'].includes(o.framing as string)) d.framing = o.framing as Settings['framing'];
    if ((PERSONAS as readonly string[]).includes(o.persona as string)) d.persona = o.persona as Persona;
    if ((VOICES as readonly string[]).includes(o.voiceId as string)) d.voiceId = o.voiceId as Voice;
  } catch { /* corrupted: keep defaults */ }
  return d;
}
