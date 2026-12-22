// The shared logic of the phone and watch apps (sections 13 and 14).
// Plain JavaScript so both apps and the tests read the same rules.

// ---- stamps: the merge rule of section 13.3, client side ----

export function makeStamp(counter, device, at = Date.now()) {
  return { time: new Date(at).toISOString().replace("Z", "Z"), counter, device };
}

export function compareStamps(a, b) {
  // newest first: time, then counter, then device id. The same order everywhere.
  if (a.time !== b.time) return a.time < b.time ? -1 : 1;
  if (a.counter !== b.counter) return a.counter - b.counter;
  return a.device < b.device ? -1 : a.device > b.device ? 1 : 0;
}

// ---- the offline queue of section 13.4 ----

export class Queue {
  constructor() {
    this.items = [];      // {id, ref, field, value, stamp}
  }
  add(edit) {
    this.items.push(edit);
    return this;
  }
  // The phone (and the watch with the phone) deletes a queued item only after the
  // laptop has confirmed BOTH the edit and the audio's hash. Sending twice is harmless.
  settle(pushResult) {
    const blobs = new Set(pushResult.blobs_confirmed || []);
    const done = new Map((pushResult.results || []).map((r) => [r.id, r.status]));
    const keep = [];
    for (const item of this.items) {
      const status = done.get(item.id);
      const audio = item.value && item.value.audio_sha;
      const bothConfirmed = status === "accepted" || status === "already";
      const hashConfirmed = !audio || blobs.has(audio);
      if (!(bothConfirmed && hashConfirmed)) keep.push(item);   // refused: keep it and try again later
    }
    this.items = keep;
    return this.items.length;
  }
  get length() { return this.items.length; }
}

// ---- the micro-roast cap of section 8.8 and 14.3: one sentence, in code ----

export function oneSentence(text) {
  const first = String(text || "").trim().split(/(?<=[.!?])\s/)[0] || "";
  return first.length > 140 ? first.slice(0, 137) + "..." : first;
}

// ---- the time-box of section 14.3: it runs on the watch itself ----

export class Timebox {
  constructor(minutes, now = () => Date.now()) {
    if (![10, 20, 30].includes(minutes)) throw new Error("pick 10, 20 or 30 minutes");
    this.minutes = minutes;
    this.now = now;
    this.endsAt = null;
  }
  start() { this.endsAt = this.now() + this.minutes * 60_000; return this; }
  running() { return this.endsAt !== null && this.now() < this.endsAt; }
  over() { return this.endsAt !== null && this.now() >= this.endsAt; }   // then the watch buzzes
}

// ---- debates of section 14.2: one question at a time (R2) ----

export class Debate {
  constructor(questions) { this.questions = [...questions]; this.answered = []; }
  current() { return this.questions[0] || null; }        // never a list
  answer(text) {
    if (!this.questions.length) return null;
    this.answered.push({ q: this.questions.shift(), a: text });
    return this.current();
  }
}

// ---- the rolling cache of section 13.4: a slice, never the full memory ----

export function rollingCache(cache, now = new Date()) {
  const weekAgo = new Date(now.getTime() - 7 * 24 * 3600_000).toISOString();
  return {
    ideas: (cache.ideas || []).filter((i) => (i.captured_at || i.last_touched_at || "") >= weekAgo),
    active_goals: (cache.active_goals || []).filter((g) => (g.status || "active") === "active"),
    open_proposals: (cache.open_proposals || []).filter((p) => (p.state || "open") === "open" || p.state === "pending"),
    latest_briefing: cache.latest_briefing || null,
    debate_packs: cache.debate_packs || [],
  };
}
