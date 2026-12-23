export type MicState = 'off' | 'asking' | 'open' | 'hearing' | 'blocked' | 'missing';
/** Microphone with local voice detection. Audio is measured, never stored or sent by this class. */
export class Microphone {
  state: MicState = 'off'; level = 0; onState: (s: MicState) => void = () => {}; onStart: () => void = () => {}; onEnd: (ms: number) => void = () => {};
  /** While the avatar talks, her own voice must be clearly beaten before it counts as an interruption. */
  avatarSpeaking = false; endPause = 700; private mode: 'hold' | 'handsfree' = 'hold';
  private stream: MediaStream | null = null; private ctx: AudioContext | null = null; private node: AnalyserNode | null = null; private timer: ReturnType<typeof setInterval> | undefined; private floor = .008; private loud = 0; private quiet = 0; private began = 0; private data = new Float32Array(1024); private want = 0;
  private set(s: MicState) { if (s !== this.state) { this.state = s; this.onState(s); } }
  async open(mode: 'hold' | 'handsfree') {
    this.mode = mode; const k = ++this.want; if (this.stream) { this.begin(); return; }
    if (!navigator.mediaDevices?.getUserMedia) { this.set('missing'); return; }
    this.set('asking');
    try { const s = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); if (k !== this.want) { s.getTracks().forEach(t => t.stop()); if (this.state === 'asking') this.set('off'); return; } this.stream = s; }
    catch (e) { if (k === this.want) this.set((e as Error).name === 'NotFoundError' ? 'missing' : 'blocked'); return; }
    this.ctx = new AudioContext(); this.node = this.ctx.createAnalyser(); this.node.fftSize = 1024; this.ctx.createMediaStreamSource(this.stream).connect(this.node); this.set('open'); this.timer = setInterval(() => this.sample(), 30); this.begin();
  }
  private begin() { this.loud = this.quiet = 0; if (this.mode === 'hold') { this.began = performance.now(); this.set('hearing'); this.onStart(); } }
  private sample() {
    this.node!.getFloatTimeDomainData(this.data); let s = 0; for (const v of this.data) s += v * v; const rms = Math.sqrt(s / this.data.length); this.level = Math.min(1, Math.max(0, (rms - this.floor) * 14)); if (this.mode === 'hold') return;
    const gate = Math.max(this.floor * 2.6, .012) * (this.avatarSpeaking ? 3.2 : 1), voiced = rms > gate; if (!voiced && this.state === 'open') this.floor = Math.min(.03, this.floor * .97 + rms * .03);
    if (this.state === 'open') { this.loud = voiced ? this.loud + 30 : Math.max(0, this.loud - 45); if (this.loud >= (this.avatarSpeaking ? 210 : 120)) { this.began = performance.now() - this.loud; this.quiet = 0; this.set('hearing'); this.onStart(); } }
    else if (this.state === 'hearing') { this.quiet = voiced ? 0 : this.quiet + 30; if (this.quiet >= this.endPause) { this.loud = 0; this.set('open'); this.onEnd(performance.now() - this.began - this.quiet); } }
  }
  /** Stops capture itself, not just the indicator. */
  close() { this.want++; const heard = this.state === 'hearing', ms = performance.now() - this.began; clearInterval(this.timer); this.stream?.getTracks().forEach(t => t.stop()); this.stream = null; void this.ctx?.close(); this.ctx = null; this.level = 0; this.set('off'); if (heard) this.onEnd(ms); }
}
