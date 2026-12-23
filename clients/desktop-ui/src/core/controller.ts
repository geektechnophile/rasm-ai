import type { AvatarBackend, Conversation, Emotion, Link, Posture, ServerEvent, SpeechSegment } from './protocol';
import { AvatarEngine, type PoseOut } from './engine';
import { EventGate } from './eventGate';
import { GESTURE } from './presets';
import { DEFAULTS, MOTION, type Settings } from './settings';
import { StateMachine } from './stateMachine';
import type { V3 } from './math';

/** Audio is supplied by the platform: Web Audio in browsers, a native module elsewhere. */
export interface SpeechPlayer {
  prepare(url: string): void;
  /** Resolves when playback has begun. `silent` is true when the audio could not play and only the clock runs. */
  play(url: string | null, duration: number, onEnd: () => void): Promise<{ silent: boolean }>;
  time(): number; level(): number; stop(): void; setVolume(v: number): void;
}
export interface Storage { get(k: string): string | null; set(k: string, v: string): void; remove(k: string): void }
export interface Message { id: number; who: 'you' | 'avatar'; text: string; sample?: boolean; stopped?: boolean; replyId?: string }
export interface View {
  link: Link; conversation: Conversation; posture: Posture; emotion: Emotion; messages: Message[];
  caption: SpeechSegment | null; partial: string; notice: { text: string; kind: 'error' | 'info' } | null; brain: string; settings: Settings;
}
const HISTORY = 'avatar.history', THINK_LIMIT = 20;

export class AvatarController {
  readonly engine = new AvatarEngine(Math.floor(Math.random() * 1e6)); readonly gate = new EventGate(); readonly fsm: StateMachine;
  userLevel: number | null = null;
  private view: View; private subs = new Set<() => void>(); private queue: SpeechSegment[] = []; private playing: SpeechSegment | null = null; private token = 0; private started = false;
  private cue: { at: number; name: SpeechSegment['gesture'] } | null = null; private ended = new Set<string>(); private dead = new Set<string>(); private id = 1; private quiet = 0; private thinking = 0; private calm = 0; private offs: (() => void)[] = [];
  constructor(private backend: AvatarBackend, private player: SpeechPlayer, private store: Storage, settings: Settings = DEFAULTS, private clock: () => number = () => Date.now()) {
    this.fsm = new StateMachine(clock); this.view = { link: 'connecting', conversation: 'idle', posture: 'standing', emotion: 'neutral', messages: this.loadHistory(settings), caption: null, partial: '', notice: null, brain: backend.name, settings };
    this.engine.onPosture = p => this.patch({ posture: p }); this.engine.onReject = w => this.fsm.reject(w); this.applySettings(settings);
  }
  start() { this.offs = [this.backend.onEvent(e => { if (this.gate.accept(e)) this.handle(e); }), this.backend.onLink(l => this.link(l))]; this.backend.connect(); }
  dispose() { this.offs.forEach(f => f()); this.offs = []; this.halt(); this.backend.disconnect(); }
  subscribe = (f: () => void) => { this.subs.add(f); return () => { this.subs.delete(f); }; };
  getView = () => this.view;
  private patch(p: Partial<View>) { this.view = { ...this.view, ...p }; if (p.messages && this.view.settings.keepHistory) this.store.set(HISTORY, JSON.stringify(p.messages.slice(-80))); this.subs.forEach(f => f()); }
  private loadHistory(s: Settings): Message[] { if (!s.keepHistory) return []; try { const a = JSON.parse(this.store.get(HISTORY) ?? '[]') as Message[]; const ok = Array.isArray(a) ? a.filter(m => typeof m.text === 'string' && (m.who === 'you' || m.who === 'avatar')) : []; this.id = 1 + ok.reduce((n, m) => Math.max(n, Number(m.id) || 0), 0); return ok; } catch { return []; } }

  // ---- user actions
  say(text: string) {
    const t = text.trim(); if (!t) return; this.quiet = 0;
    if (this.view.link !== 'online') { this.patch({ notice: { kind: 'error', text: 'Not connected to the assistant yet. Your message was not sent.' } }); return; }
    if (this.busy) this.cancel('button'); this.wake(); this.patch({ messages: [...this.view.messages, { id: this.id++, who: 'you', text: t }], notice: null }); this.backend.send({ type: 'userText', text: t }); this.go('thinking');
  }
  speechStart() { this.quiet = 0; if (this.view.conversation === 'speaking' || this.view.conversation === 'thinking') this.cancel('voice'); this.wake(); this.patch({ notice: null, partial: '' }); this.go('listening'); this.backend.send({ type: 'userSpeechStart' }); }
  speechEnd(durationMs: number, audio?: { mime: string; base64: string }) { if (this.view.conversation !== 'listening') return; this.userLevel = null; this.go('thinking'); this.backend.send({ type: 'userSpeechEnd', durationMs, ...(audio ? { audio } : {}) }); }
  get busy() { return this.view.conversation === 'speaking' || this.view.conversation === 'thinking'; }
  cancel(reason: 'voice' | 'button' | 'keyboard') {
    if (!this.busy) return; const r = this.playing?.replyId ?? this.queue[0]?.replyId; for (const s of this.queue) this.dead.add(s.replyId); if (r) this.dead.add(r);
    this.halt(); this.backend.send({ type: 'cancel', reason }); this.engine.relax(); this.engine.setEmotion('neutral', 0);
    this.patch({ emotion: 'neutral', messages: r ? this.view.messages.map(m => m.replyId === r ? { ...m, stopped: true } : m) : this.view.messages }); this.go('idle');
  }
  setSettings(s: Partial<Settings>) { const n = { ...this.view.settings, ...s }; this.store.set('avatar.settings', JSON.stringify(n)); if (!n.keepHistory) this.store.remove(HISTORY); if (n.persona !== this.view.settings.persona) this.backend.send({ type: 'persona', persona: n.persona }); if (n.voiceId !== this.view.settings.voiceId) this.backend.send({ type: 'voice', voice: n.voiceId }); this.applySettings(n); this.patch({ settings: n }); }
  private applySettings(s: Settings) { this.engine.motion = MOTION[s.motion]; this.engine.emotionScale = s.emotion; this.player.setVolume(s.muted ? 0 : s.volume); }
  clearData() { if (this.busy) this.cancel('button'); this.store.remove(HISTORY); this.backend.send({ type: 'clearData' }); this.patch({ messages: [], caption: null, notice: { kind: 'info', text: 'Conversation deleted from this device.' } }); }
  dismiss() { this.patch({ notice: null }); }
  notify(text: string, kind: 'error' | 'info' = 'info') { this.patch({ notice: { text, kind } }); }

  // ---- backend events
  private link(l: Link) { if (l !== 'online' && this.view.link === 'online' && this.busy) { this.halt(); this.go('idle'); } if (l === this.view.link) return; this.patch({ link: l, notice: l === 'offline' ? { kind: 'error', text: 'Connection to the assistant lost. Trying again.' } : l === 'online' && this.view.notice?.text.startsWith('Connection') ? null : this.view.notice }); }
  private handle(e: ServerEvent) {
    switch (e.type) {
      case 'session': this.engine.setPosture(e.payload.posture); this.engine.setEmotion(e.payload.emotion, .4); this.patch({ brain: e.payload.brain }); this.backend.send({ type: 'persona', persona: this.view.settings.persona }); this.backend.send({ type: 'voice', voice: this.view.settings.voiceId }); if (e.payload.conversation === 'idle' && !this.playing) this.go('idle'); break;
      case 'conversation': if (!(this.playing && e.payload.state !== 'listening')) this.go(e.payload.state); break;
      case 'transcript': if (!e.payload.final) { this.patch({ partial: e.payload.text }); break; } this.patch({ partial: '', messages: [...this.view.messages, { id: this.id++, who: 'you', text: e.payload.text, ...(e.payload.sample ? { sample: true } : {}) }] }); break;
      case 'emotion': this.engine.setEmotion(e.payload.emotion, e.payload.intensity); this.patch({ emotion: e.payload.emotion }); break;
      case 'gesture': this.engine.play(e.payload.name); break;
      case 'posture': this.engine.setPosture(e.payload.posture); break;
      case 'speech': if (this.dead.has(e.payload.replyId)) break; if (e.payload.audioUrl) this.player.prepare(e.payload.audioUrl); this.queue.push(e.payload); if (!this.playing) void this.next(); break;
      case 'replyEnd': this.ended.add(e.payload.replyId); if (!this.playing && !this.queue.length && this.view.conversation !== 'listening' && !this.dead.has(e.payload.replyId)) this.go('idle'); break;
      case 'error': this.halt(); this.go('idle'); this.patch({ notice: { kind: 'error', text: e.payload.message } }); break;
    }
  }
  private async next() {
    const s = this.queue.shift(); const tk = ++this.token; this.playing = s ?? null; this.started = false;
    if (!s) { this.patch({ caption: null }); this.calm = 1.1; this.go('idle'); return; }
    const r = await this.player.play(s.audioUrl, s.duration, () => { if (tk !== this.token) return; this.backend.send({ type: 'playback', replyId: s.replyId, index: s.index, phase: 'finished' }); void this.next(); });
    if (tk !== this.token) return; this.started = true; this.calm = 0; this.quiet = 0; this.go('speaking'); this.engine.setEmotion(s.emotion, s.intensity);
    this.cue = s.gesture ? { name: s.gesture, at: Math.max(0, (s.words[s.gesture.word]?.[1] ?? 0) - GESTURE[s.gesture.name].stroke) } : null;
    const last = this.view.messages[this.view.messages.length - 1], same = last?.replyId === s.replyId && last.who === 'avatar';
    this.patch({ caption: s, emotion: s.emotion, messages: same ? [...this.view.messages.slice(0, -1), { ...last!, text: `${last!.text} ${s.text}` }] : [...this.view.messages, { id: this.id++, who: 'avatar', text: s.text, replyId: s.replyId }], ...(r.silent && s.audioUrl ? { notice: { kind: 'error' as const, text: 'Sound is not available right now, so captions are carrying the reply.' } } : {}) });
    this.backend.send({ type: 'playback', replyId: s.replyId, index: s.index, phase: 'started' });
  }
  private halt() { this.token++; this.player.stop(); this.queue = []; this.playing = null; this.started = false; this.cue = null; this.thinking = 0; this.patch({ caption: null }); }
  private go(to: Conversation) { if (!this.fsm.go(to, this.engine.target)) return; this.thinking = 0; this.engine.conversation = to; if (this.view.conversation !== to) this.patch({ conversation: to }); }
  private wake() { if (this.engine.target === 'sleeping') this.engine.setPosture('sitting'); }

  /** Called once per rendered frame. */
  update(dt: number, camera: V3): PoseOut {
    const p = this.playing, t = this.player.time(), live = p && this.started; if (live && this.cue?.name && t >= this.cue.at) { this.engine.play(this.cue.name.name); this.cue = null; }
    return this.engine.update(dt, { camera, speech: live ? { seg: p, time: t, level: this.player.level() } : null, userLevel: this.view.conversation === 'listening' ? this.userLevel : null });
  }
  /** Called about four times a second, also while the window is hidden. */
  tick(dt: number) {
    if (this.calm > 0) { this.calm -= dt; if (this.calm <= 0 && this.view.conversation !== 'speaking') { this.engine.setEmotion('neutral', 0); this.patch({ emotion: 'neutral' }); } }
    if (this.view.conversation === 'thinking') { this.thinking += dt; if (this.thinking > THINK_LIMIT) { this.halt(); this.backend.send({ type: 'cancel', reason: 'button' }); this.go('idle'); this.notify('The assistant took too long to answer. Please try again.', 'error'); } }
    const limit = this.view.settings.sleepMinutes * 60; if (this.view.conversation !== 'idle' || !limit) { this.quiet = 0; return; }
    this.quiet += dt; const now = this.engine.target; if (this.quiet > limit) { if (now !== 'sleeping') this.engine.setPosture('sleeping'); } else if (this.quiet > limit * .6 && now !== 'sitting' && now !== 'sleeping') this.engine.setPosture('sitting');
  }
  get speechTime() { return this.started ? this.player.time() : 0; }
}
