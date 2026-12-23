import { checkEvent, type ServerEvent } from './protocol';
/** Drops duplicates, late events and anything that breaks the contract. Unknown versions are logged, never fatal. */
export class EventGate {
  private session = ''; private last = -1; log: string[] = [];
  accept(e: unknown): e is ServerEvent {
    const bad = checkEvent(e); if (bad) return this.no(bad);
    const ev = e as ServerEvent; if (ev.sessionId !== this.session) { this.session = ev.sessionId; this.last = -1; }
    if (ev.seq <= this.last) return this.no(`stale seq ${ev.seq}`);
    this.last = ev.seq; return true;
  }
  private no(why: string) { this.log.push(why); if (this.log.length > 100) this.log.shift(); return false; }
}
