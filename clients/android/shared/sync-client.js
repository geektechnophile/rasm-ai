// The sync client: the phone always calls the laptop, never the other way round
// (section 13.1). It queues offline and replays on reconnection with zero data loss.

import { Queue, makeStamp } from "./synckit.js";

export class SyncClient {
  constructor({ url, device, fetcher = fetch }) {
    this.url = url;
    this.device = device;                       // "phone-1" etc. — part of every stamp
    this.fetch = fetcher;
    this.queue = new Queue();
    this.counter = 0;
    this.rev = 0;
  }

  async pair(code, name) {
    const r = await this.fetch(`${this.url}/sync/v1/pair`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, name }),
    });
    return r.json();
  }

  edit(ref, field, value) {
    this.queue.add({ id: `e${++this.counter}-${this.device}`, ref, field, value,
                     stamp: makeStamp(this.counter, this.device) });
  }

  capture(text, audioSha) {
    this.edit({ type: "capture", id: `c${++this.counter}-${this.device}` }, "seed",
               { text, audio_sha: audioSha });
  }

  // Replays the queue. Anything refused stays queued and is tried again later.
  // The airplane-mode rule: while fetch throws, the queue only grows.
  async sync() {
    if (!this.queue.length) return { queued: 0 };
    let out;
    try {
      const r = await this.fetch(`${this.url}/sync/v1/push`, {
        method: "POST", headers: this.headers(), body: JSON.stringify({ edits: this.queue.items }),
      });
      out = await r.json();
    } catch {
      return { queued: this.queue.length, offline: true };    // no internet, no home Wi-Fi: keep everything
    }
    if (out.error) return { queued: this.queue.length, error: out.error.code };
    this.queue.settle(out);
    this.rev = out.rev ?? this.rev;
    return { queued: this.queue.length, rev: this.rev };
  }

  async pull() {
    const r = await this.fetch(`${this.url}/sync/v1/pull?since=${this.rev}`, { headers: this.headers() });
    const out = await r.json();
    if (!out.error) this.rev = out.rev ?? this.rev;
    return out;
  }

  async cache() {
    const r = await this.fetch(`${this.url}/sync/v1/cache`, { headers: this.headers() });
    return r.json();
  }

  headers() {
    return this.token ? { "Content-Type": "application/json", Authorization: `Bearer ${this.token}` }
                      : { "Content-Type": "application/json" };
  }
}
