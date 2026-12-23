import type { Conversation, Gesture, Posture } from './protocol';
/** Conversation is one axis; emotion, gesture and posture run in parallel with it. */
const NEXT: Record<Conversation, Conversation[]> = {
  idle: ['listening', 'thinking', 'speaking'],
  listening: ['idle', 'thinking', 'speaking'],
  thinking: ['idle', 'listening', 'speaking'],
  speaking: ['idle', 'listening', 'thinking'],
};
const ROUTES: Record<Posture, Partial<Record<Posture, Posture>>> = {
  // from -> (target -> next step). Missing entry means a direct change is allowed.
  sleeping: { standing: 'sitting', walking: 'sitting', leaning: 'sitting', bending: 'sitting', turning: 'sitting' },
  sitting: { walking: 'standing', leaning: 'standing', bending: 'standing', turning: 'standing' },
  walking: { sleeping: 'standing', sitting: 'standing', leaning: 'standing', bending: 'standing', turning: 'standing' },
  leaning: { sleeping: 'standing', sitting: 'standing', walking: 'standing', bending: 'standing', turning: 'standing' },
  bending: { sleeping: 'standing', sitting: 'standing', walking: 'standing', leaning: 'standing', turning: 'standing' },
  turning: { sleeping: 'standing', sitting: 'standing', walking: 'standing', leaning: 'standing', bending: 'standing' },
  standing: { sleeping: 'sitting' },
};
export const nextPosture = (from: Posture, to: Posture): Posture => (from === to ? to : ROUTES[from][to] ?? to);
export function postureRoute(from: Posture, to: Posture): Posture[] {
  const r: Posture[] = []; let c = from;
  while (c !== to && r.length < 6) { c = nextPosture(c, to); r.push(c); }
  return r;
}
/** Arms are busy or the character is asleep: hand gestures are refused. */
export const gestureAllowed = (p: Posture, _g: Gesture) => p !== 'sleeping' && p !== 'bending' && p !== 'turning';

export interface Rejection { at: number; what: string }
export class StateMachine {
  conversation: Conversation = 'idle';
  rejected: Rejection[] = [];
  constructor(private now: () => number = () => 0) {}
  go(to: Conversation, posture: Posture): boolean {
    if (to === this.conversation) return true;
    if (!NEXT[this.conversation].includes(to)) return this.reject(`${this.conversation} -> ${to}`);
    if (posture === 'sleeping' && to !== 'idle') return this.reject(`${to} while sleeping`);
    this.conversation = to; return true;
  }
  reject(what: string) { this.rejected.push({ at: this.now(), what }); if (this.rejected.length > 50) this.rejected.shift(); return false; }
}
