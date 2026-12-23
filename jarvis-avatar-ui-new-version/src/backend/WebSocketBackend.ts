import { PROTOCOL_VERSION, type AvatarBackend, type ClientCommand, type Link, type ServerEvent } from '../core/protocol';
interface Sock { readyState: number; send(d: string): void; close(): void; onopen: (() => void) | null; onclose: (() => void) | null; onerror: ((e: unknown) => void) | null; onmessage: ((e: { data: unknown }) => void) | null }
/** Connects the UI to the real backend. Reconnects by itself within five seconds. */
export class WebSocketBackend implements AvatarBackend {
  readonly name = 'Local backend';
  private ws: Sock | null = null; private ev = new Set<(e: ServerEvent) => void>(); private ln = new Set<(l: Link) => void>(); private tries = 0; private timer: ReturnType<typeof setTimeout> | undefined; private open = false; private lastSeq = -1;
  constructor(private url: string, private token = '', private make: (u: string) => Sock = u => new WebSocket(u) as unknown as Sock) {}
  onEvent(f: (e: ServerEvent) => void) { this.ev.add(f); return () => { this.ev.delete(f); }; }
  onLink(f: (l: Link) => void) { this.ln.add(f); return () => { this.ln.delete(f); }; }
  connect() { this.open = true; this.link('connecting'); this.dial(); }
  disconnect() { this.open = false; clearTimeout(this.timer); const w = this.ws; this.ws = null; w?.close(); }
  send(c: ClientCommand) { if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ v: PROTOCOL_VERSION, ts: Date.now(), ...c })); }
  private link(l: Link) { this.ln.forEach(f => f(l)); }
  private dial() {
    let w: Sock; try { w = this.make(this.url); } catch { this.retry(); return; } this.ws = w;
    w.onopen = () => { this.tries = 0; w.send(JSON.stringify({ v: PROTOCOL_VERSION, type: 'hello', token: this.token, lastSeq: this.lastSeq })); this.link('online'); };
    // Events are validated and ordered by EventGate in the controller.
    w.onmessage = m => { let e: unknown; try { e = JSON.parse(String(m.data)); } catch { return; } const s = (e as ServerEvent | null)?.seq; if (typeof s === 'number') this.lastSeq = s; this.ev.forEach(f => f(e as ServerEvent)); };
    w.onerror = () => {}; w.onclose = () => { if (this.ws !== w) return; this.ws = null; if (this.open) { this.link('offline'); this.retry(); } };
  }
  private retry() { if (this.open) this.timer = setTimeout(() => this.dial(), Math.min(4000, 400 * 2 ** this.tries++)); }
}
