import type { SpeechPlayer } from '../core/controller';
/** Plays reply audio. The avatar's mouth reads time() from the same clock as the sound. */
export class WebAudioPlayer implements SpeechPlayer {
  private ctx: AudioContext | null = null; private gain!: GainNode; private meter!: AnalyserNode; private buf = new Map<string, Promise<AudioBuffer>>(); private src: AudioBufferSourceNode | null = null; private t0 = 0; private wall = 0; private silent = true; private running = false; private vol = 1; private timer: ReturnType<typeof setTimeout> | undefined; private data = new Uint8Array(256); private ticket = 0;
  private audio() { if (!this.ctx) { const c = this.ctx = new AudioContext({ latencyHint: 'interactive' }); this.gain = c.createGain(); this.gain.gain.value = this.vol; this.meter = c.createAnalyser(); this.meter.fftSize = 256; this.meter.connect(this.gain); this.gain.connect(c.destination); } return this.ctx; }
  /** Browsers only allow sound after a tap or key press. */
  unlock() { const c = this.audio(); if (c.state === 'suspended') void c.resume(); }
  prepare(url: string) { if (this.buf.has(url)) return; const p = fetch(url).then(r => { if (!r.ok || r.headers.get('content-type')?.includes('text/html')) throw new Error('audio ' + r.status); return r.arrayBuffer(); }).then(b => this.audio().decodeAudioData(b)); p.catch(() => this.buf.delete(url)); this.buf.set(url, p); if (this.buf.size > 40) this.buf.delete(this.buf.keys().next().value!); }
  async play(url: string | null, duration: number, onEnd: () => void) {
    this.stop(); const k = ++this.ticket; let b: AudioBuffer | null = null;
    if (url) { this.prepare(url); b = await (this.buf.get(url) ?? Promise.reject()).catch(() => null) as AudioBuffer | null; if (k !== this.ticket) return { silent: true }; const c = this.audio(); if (c.state === 'suspended') await Promise.race([c.resume(), new Promise(r => setTimeout(r, 250))]).catch(() => {}); if (k !== this.ticket) return { silent: true }; if (c.state !== 'running') b = null; }
    this.running = true;
    if (b) { const c = this.audio(), s = c.createBufferSource(); s.buffer = b; const g = c.createGain(); s.connect(g).connect(this.meter); (s as unknown as { g: GainNode }).g = g; s.onended = () => { if (k === this.ticket && this.running) { this.running = false; onEnd(); } }; this.t0 = c.currentTime + .02; s.start(this.t0); this.src = s; this.silent = false; return { silent: false }; }
    this.silent = true; this.wall = performance.now(); this.timer = setTimeout(() => { if (k === this.ticket) { this.running = false; onEnd(); } }, duration * 1000); return { silent: true };
  }
  time() { if (!this.running) return 0; if (this.silent) return (performance.now() - this.wall) / 1000; const c = this.ctx!; return Math.max(0, c.currentTime - this.t0 - (c.outputLatency || c.baseLatency || 0)); }
  level() { if (!this.running || this.silent) return 0; this.meter.getByteTimeDomainData(this.data); let s = 0; for (const v of this.data) s += ((v - 128) / 128) ** 2; return Math.sqrt(s / this.data.length); }
  stop() { this.ticket++; this.running = false; clearTimeout(this.timer); const s = this.src; this.src = null; if (s) { const c = this.ctx!, g = (s as unknown as { g: GainNode }).g; s.onended = null; g.gain.setTargetAtTime(0, c.currentTime, .012); try { s.stop(c.currentTime + .06); } catch { /* already stopped */ } } }
  setVolume(v: number) { this.vol = v; if (this.ctx) this.gain.gain.setTargetAtTime(v, this.ctx.currentTime, .02); }
  async decode(url: string) { this.prepare(url); return this.buf.get(url)!; }
}
