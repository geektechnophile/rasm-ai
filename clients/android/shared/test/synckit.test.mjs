import test from "node:test";
import assert from "node:assert/strict";

import { Queue, Timebox, Debate, oneSentence, rollingCache, makeStamp, compareStamps } from "../synckit.js";
import { SyncClient } from "../sync-client.js";

test("stamps order by time, counter, device", () => {
  assert.equal(compareStamps(makeStamp(1, "a", 1000), makeStamp(1, "a", 2000)), -1);
  assert.equal(compareStamps(makeStamp(5, "a", 2000), makeStamp(2, "a", 2000)), 3);
  assert.equal(compareStamps(makeStamp(2, "a", 2000), makeStamp(2, "b", 2000)), -1);
});

test("the queue deletes only when both the edit and the hash are confirmed", () => {
  const q = new Queue();
  q.add({ id: "e1", value: { audio_sha: "aaa" }, stamp: makeStamp(1, "w") });
  q.add({ id: "e2", value: { audio_sha: "bbb" }, stamp: makeStamp(2, "w") });
  q.add({ id: "e3", value: { audio_sha: "ccc" }, stamp: makeStamp(3, "w") });
  // e1: accepted but its audio was not confirmed -> keep. e2: both -> drop. e3: refused -> keep.
  const left = q.settle({ results: [{ id: "e1", status: "accepted" }, { id: "e2", status: "accepted" },
                                    { id: "e3", status: "refused" }],
                          blobs_confirmed: ["bbb"] });
  assert.equal(left, 2);
  assert.deepEqual(q.items.map((i) => i.id), ["e1", "e3"]);
});

test("the micro-roast is one sentence, in code", () => {
  assert.equal(oneSentence("It died again. What a surprise. Ship it."), "It died again.");
  assert.equal(oneSentence("Only one sentence here!"), "Only one sentence here!");
  assert.equal(oneSentence("x".repeat(200)).length, 140);
});

test("the time-box runs on the watch: 10, 20 or 30 minutes and buzzes over", () => {
  let clock = 0;
  const box = new Timebox(10, () => clock);
  assert.throws(() => new Timebox(15));
  box.start();
  clock = 9 * 60_000;
  assert.ok(box.running());
  clock = 11 * 60_000;
  assert.ok(box.over());            // then it buzzes
});

test("a debate asks one question at a time, never a list", () => {
  const d = new Debate(["Why now?", "What would you cut?", "How do you know?"]);
  assert.equal(d.current(), "Why now?");
  assert.equal(d.answer("because"), "What would you cut?");
  assert.equal(d.questions.length, 2);        // the rest stays hidden until you answer
});

test("the rolling cache keeps seven days and nothing else", () => {
  const now = new Date("2026-12-22T12:00:00Z");
  const slice = rollingCache({
    ideas: [{ text: "fresh", captured_at: "2026-12-20T00:00:00Z" }, { text: "old", captured_at: "2026-12-01T00:00:00Z" }],
    active_goals: [{ title: "on", status: "active" }, { title: "off", status: "dropped" }],
    open_proposals: [{ state: "pending" }],
    latest_briefing: { text: "whisper" },
    debate_packs: [{ body: "q" }],
  }, now);
  assert.deepEqual(slice.ideas.map((i) => i.text), ["fresh"]);
  assert.deepEqual(slice.active_goals.map((g) => g.title), ["on"]);
  assert.equal(slice.open_proposals.length, 1);
  assert.equal(slice.latest_briefing.text, "whisper");
});

test("offline the queue only grows; on reconnection it replays with zero loss", async () => {
  let online = false;
  const served = [];
  const fetcher = async (url, opts = {}) => {
    if (!online) throw new Error("airplane mode");
    served.push(JSON.parse(opts.body));
    return { json: async () => ({ rev: 7, results: served[served.length - 1].edits.map((e) => ({ id: e.id, status: "accepted" })),
                                 blobs_confirmed: [] }) };
  };
  const client = new SyncClient({ url: "https://jarvis.lan:8444", device: "watch-1", fetcher });
  client.capture("first", null);
  client.capture("second", null);
  assert.equal((await client.sync()).offline, true);
  assert.equal(client.queue.length, 2);        // airplane mode: nothing lost
  online = true;
  const out = await client.sync();
  assert.equal(out.queued, 0);                 // zero loss on reconnection
  assert.equal(served.length, 1);
  assert.equal(served[0].edits.length, 2);
  assert.equal(client.rev, 7);
});
