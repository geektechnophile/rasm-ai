import { PROTOCOL_VERSION, type AvatarBackend, type ClientCommand, type Emotion, type Gesture, type Link, type Posture, type ServerEvent, type ServerEventBody, type Viseme } from '../../core/protocol';
import repliesJson from './replies.json';
import speechJson from './speech.json';
interface Line { text: string; emotion: Emotion; intensity: number; gesture?: Gesture; on?: string }
interface Reply { id: string; match: string[]; try?: string; posture?: Posture; postureAfter?: boolean; sentences: Line[] }
interface Clip { duration: number; visemes: [Viseme, number, number][]; words: [string, number, number][]; wordTiming: string }
const REPLIES = repliesJson as unknown as Reply[], CLIPS = speechJson as unknown as Record<string, Clip>;
export const PROMPTS = REPLIES.filter(r => r.try).map(r => ({ text: r.try!, move: !!r.posture }));
const words = (s: string) => ` ${s.toLowerCase().replace(/[^a-z' ]+/g, ' ').replace(/\s+/g, ' ').trim()} `;
/** Longest matching phrase wins, so "stand up" is not mistaken for something shorter. */
export function findReply(text: string): Reply {
  const w = words(text); let best: Reply | undefined, n = 0;
  if (w.trim() === '') return REPLIES.find(r => r.id === 'silence')!;
  for (const r of REPLIES) for (const m of r.match) if (w.includes(` ${m} `) && m.length > n) { best = r; n = m.length; }
  return best ?? REPLIES.find(r => r.id === 'unclear')!;
}
/** Phrases "heard" when you use the microphone. The demo backend has no speech recognition. */
const HEARD = ['Hey, good to see you', 'Tell me a joke', 'I passed my exam!', 'Explain how a rocket works', 'Sit down', 'I had a really bad day', 'Stand up', 'Give me an idea', 'Tell me a story'];

/** Stand-in for the real backend: same contract, fixed data, no network. */
export class HardcodedBackend implements AvatarBackend {
  readonly name = 'Demo backend';
  private ev = new Set<(e: ServerEvent) => void>(); private ln = new Set<(l: Link) => void>(); private timers = new Set<ReturnType<typeof setTimeout>>(); private seq = 0; private session = ''; private heard = 0; private n = 0; private posture: Posture = 'standing'; private online = false; private after: { id: string; last: number; posture: Posture } | null = null;
  /** Test hook: makes the next request fail in a chosen way. */
  failNext: 'error' | 'timeout' | 'noAudio' | 'noTimings' | null = null;
  constructor(private base = '', private thinkMs = 1100) {}
  onEvent(f: (e: ServerEvent) => void) { this.ev.add(f); return () => { this.ev.delete(f); }; }
  onLink(f: (l: Link) => void) { this.ln.add(f); return () => { this.ln.delete(f); }; }
  connect() { this.ln.forEach(f => f('connecting')); this.later(150, () => { this.session = `demo-${Date.now().toString(36)}`; this.seq = 0; this.online = true; this.ln.forEach(f => f('online')); this.emit({ type: 'session', payload: { conversation: 'idle', posture: this.posture, emotion: 'neutral', brain: this.name } }); }); }
  disconnect() { this.stop(); this.online = false; }
  /** Test hook: the link drops and comes back by itself. */
  dropLink(ms = 3000) { this.stop(); this.online = false; this.ln.forEach(f => f('offline')); this.later(ms, () => this.connect()); }
  send(c: ClientCommand) {
    if (!this.online) return;
    switch (c.type) {
      case 'userText': this.stop(); this.answer(c.text); break;
      case 'userSpeechStart': this.stop(); this.emit({ type: 'conversation', payload: { state: 'listening' } }); break;
      case 'userSpeechEnd': { this.stop(); this.emit({ type: 'conversation', payload: { state: 'thinking' } }); if (c.durationMs < 350) { this.answer(''); break; } const t = HEARD[this.heard++ % HEARD.length]!; this.later(350, () => { this.emit({ type: 'transcript', payload: { text: t, final: true, sample: true } }); this.answer(t); }); break; }
      case 'cancel': { this.stop(); const id = `r${this.n}`; this.emit({ type: 'replyEnd', payload: { replyId: id, cancelled: true } }); break; }
      case 'playback': if (c.phase === 'finished' && this.after?.id === c.replyId && c.index === this.after.last) { this.setPosture(this.after.posture); this.after = null; } break;
      case 'persona': break;                 // the demo has one personality of its own
      case 'voice': break;                   // and one voice
      case 'clearData': this.stop(); this.heard = 0; break;
    }
  }
  private answer(text: string) {
    const fail = this.failNext; this.failNext = null; this.emit({ type: 'conversation', payload: { state: 'thinking' } }); if (fail === 'timeout') return;
    this.later(this.thinkMs, () => {
      if (fail === 'error') { this.emit({ type: 'error', payload: { code: 'BRAIN_DOWN', message: 'The assistant stopped before it could answer. Please try again.', recoverable: true } }); return; }
      const r = findReply(text), id = `r${++this.n}`; if (r.posture && !r.postureAfter) this.setPosture(r.posture);
      if (r.posture && r.postureAfter) this.after = { id, last: r.sentences.length - 1, posture: r.posture };
      r.sentences.forEach((s, i) => this.later(i * 120, () => {
        const c = CLIPS[`${r.id}-${i + 1}`]!, w = s.on ? c.words.findIndex(x => x[0].toLowerCase() === s.on) : -1;
        this.emit({ type: 'speech', payload: { replyId: id, index: i, text: s.text, audioUrl: fail === 'noAudio' ? `${this.base}voice/missing.mp3` : `${this.base}voice/${r.id}-${i + 1}.mp3`, duration: c.duration, visemes: fail === 'noTimings' ? [] : c.visemes, words: c.words, emotion: s.emotion, intensity: s.intensity, ...(s.gesture ? { gesture: { name: s.gesture, word: Math.max(0, w) } } : {}) } });
        if (i === r.sentences.length - 1) this.emit({ type: 'replyEnd', payload: { replyId: id, cancelled: false } });
      }));
    });
  }
  private setPosture(p: Posture) { this.posture = p === 'bending' || p === 'turning' ? 'standing' : p; this.emit({ type: 'posture', payload: { posture: p } }); }
  private emit(b: ServerEventBody) { const e = { ...b, v: PROTOCOL_VERSION, sessionId: this.session, seq: ++this.seq, ts: Date.now() } as ServerEvent; this.ev.forEach(f => f(e)); }
  private later(ms: number, f: () => void) { const t = setTimeout(() => { this.timers.delete(t); f(); }, ms); this.timers.add(t); }
  private stop() { this.timers.forEach(clearTimeout); this.timers.clear(); this.after = null; }
}
