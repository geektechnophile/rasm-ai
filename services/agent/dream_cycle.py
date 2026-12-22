"""The dream cycle (section 8.6): nine stages overnight, each its own run.

It crosses links, flags the 30-day Idea Half-Life, checks principles, and writes the
Morning Whisper — at most 105 words in three parts, spoken and timed, cut to 45 seconds.
It changes nothing on its own: bigger plans come out as proposals (section 8.1).

A dated file (`data/agent/dream-YYYY-MM-DD`) keeps it to one run per night.
"""
import json
import os
import re

WHISPER_LIMIT = 105                                     # words (section 8.6)
WHISPER_SECONDS = 45


def _day(now=None):
    from datetime import datetime, timezone
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")


def already_ran(data_dir, day=None):
    return os.path.exists(os.path.join(data_dir, f"dream-{day or _day()}"))


def _mark(data_dir, day=None):
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, f"dream-{day or _day()}"), "w") as f:
        f.write("done\n")


# ---------- stage 0: a basic briefing that needs no LLM ----------
def basic_briefing(store):
    goals = store.goals() or []
    seeds = store.seeds() or []
    stale = store.stale() or []
    open_loops = [s for s in seeds if s.get("status") in ("seed", "active", "stalled")]
    stalled = [g for g in goals if g.get("status") == "stalled" or int(g.get("wins") or 0) == 0]
    lines = [
        f"{len(open_loops)} open ideas, {len(stale)} of them untouched for a month.",
        f"{len(stalled)} goals have no win yet." if stalled else "Every goal has a win this cycle.",
        "The rest of the briefing needs the night run." ,
    ]
    return " ".join(lines)[:600]


# ---------- stage 2: cross-day threads ----------
def link_threads(store, llm, *, week):
    """Compare this week's ideas with all others; link the ones that share a cause, goal or method."""
    linked = []
    for idea in week:
        matches = store.similar(idea.get("transcript") or "", ("thought_seeds",), 0.45, 5)
        for other in matches:
            if other.get("id") == idea.get("id"):
                continue
            if (other.get("captured_at") or "")[:10] == (idea.get("captured_at") or "")[:10]:
                continue                                  # a cross-day thread only
            if float(other.get("similarity", 0) or 0) < 0.45:
                continue
            verdict = llm.ask(
                [{"role": "system",
                  "content": "Two ideas of the same person. Do they share a cause, goal or method?"},
                 {"role": "user",
                  "content": f"<note>A: {idea.get('transcript', '')[:200]}\nB: {other.get('transcript', '')[:200]}</note>"}],
                out="LinkVerdict", role="night", max_tokens=120) or {}
            if not verdict.get("related") or float(verdict.get("confidence") or 0) < 0.6:
                continue
            edge = store.edge(created_by="dream", src_type="thought_seeds", src_id=idea["id"],
                              dst_type="thought_seeds", dst_id=other["id"], relation="relates_to",
                              reason=verdict.get("reason", "shared cause, goal or method"))
            linked.append(edge)
    return linked


# ---------- stage 3: the 30-day Idea Half-Life ----------
def half_life(store):
    """Up to 5 proposals: revive, merge or archive (section 8.6)."""
    stale = (store.stale() or [])[:5]
    proposals = []
    for idea in stale:
        action = "archive" if int(idea.get("idle_days") or 0) > 60 else "revive"
        proposals.append(store.proposal_put(
            action=action, target_type="thought_seeds", target_id=idea["id"],
            patch={"status": action}, run_id=None,
            reason=f"untouched for {idea.get('idle_days')} days (Idea Half-Life)"))
    return proposals


# ---------- stage 5: nudges for the day ----------
def progress_nudges(store):
    nudges = []
    for goal in (store.goals() or []):
        if int(goal.get("wins") or 0) == 0 and goal.get("status") == "active":
            from agent.nudges import allowed
            if allowed(store, "laptop")["ok"]:
                nudge = store.nudge_put(kind="goal", text=f"Work on “{goal['title']}” today — the smallest step.",
                                        device="laptop")
                nudges.append(nudge)
                break                                    # one nudge per wake; the limit does the rest
    return nudges


# ---------- stage 7: the Morning Whisper ----------
def cut_at_sentence(text, words):
    kept, total = [], 0
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        count = len(sentence.split())
        if total + count > words:
            break
        kept.append(sentence)
        total += count
    return " ".join(kept)


def whisper(store, llm, *, speak=None):
    """At most 105 words in three parts: open loops, the strongest thread, one question."""
    seeds = store.seeds() or []
    goals = store.goals() or []
    open_loops = [s for s in seeds if s.get("status") in ("seed", "active", "stalled")]
    threads = {}
    for s in seeds:
        threads.setdefault(s.get("thread_id") or "none", []).append(s)
    strongest = max(threads.values(), key=len) if threads else []
    prompt = [
        {"role": "system",
         "content": "Write the Morning Whisper: at most 105 words, three parts in order — open loops, "
                    "the strongest recent thread, one provocative question. One breath, no fluff, "
                    "no markdown. Facts only from the note."},
        {"role": "user",
         "content": "<note>" + json.dumps({
             "open_loops": [s.get("transcript", "")[:80] for s in open_loops[:5]],
             "strongest_thread": [s.get("transcript", "")[:80] for s in strongest[:3]],
             "goals_without_wins": [g.get("title") for g in goals if int(g.get("wins") or 0) == 0][:3],
         }, ensure_ascii=False) + "</note>"},
    ]
    text = (llm.ask(prompt, role="night", max_tokens=220) or "").strip()
    words = text.split()
    if len(words) > WHISPER_LIMIT:
        text = cut_at_sentence(text, WHISPER_LIMIT)
    audio_ms = None
    if speak:
        try:
            said = speak(text)
            audio_ms = said.get("audio_ms")
        except Exception:
            audio_ms = None
    if audio_ms and audio_ms > WHISPER_SECONDS * 1000:
        text = cut_at_sentence(text, int(len(text.split()) * 0.8))
        words = text.split()
        if len(words) > WHISPER_LIMIT:
            text = cut_at_sentence(text, WHISPER_LIMIT)
        if speak:
            try:
                audio_ms = speak(text).get("audio_ms")
            except Exception:
                pass
    return text, audio_ms


def dream(store, llm, events, *, data_dir="/data/agent", speak=None, now=None):
    """One night's run. Returns what each stage produced; changes nothing but links, notes and logs."""
    day = _day(now)
    if already_ran(data_dir, day):
        return {"day": day, "already_ran": True}
    _mark(data_dir, day)

    report = {"day": day, "stages": {}}
    report["stages"]["0_prepare"] = {"briefing": "basic"}

    # 1 catch up: concept notes for ideas still waiting
    noted = []
    for idea in (store.seeds() or []):
        if int(idea.get("notes") or 0) == 0:
            note = llm.ask(
                [{"role": "system",
                  "content": "Turn this idea into its concept card. Facts only from the note."},
                 {"role": "user", "content": f"<note>{(idea.get('transcript') or '')[:600]}</note>"}],
                out="SeedCard", role="night", max_tokens=300)
            if note:
                body = note if isinstance(note, str) else json.dumps(note, ensure_ascii=False)
                store.draft_put(kind="concept_note",
                                title=(note.get("title") if isinstance(note, dict) else None)
                                      or (idea.get("transcript") or "idea")[:60],
                                body=body, seed_id=idea["id"])
                noted.append(idea["id"])
    report["stages"]["1_catch_up"] = {"concept_notes": noted}

    # 2 link: cross-day threads
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    week = [s for s in (store.seeds() or []) if (s.get("captured_at") or "") >= cutoff]
    linked = link_threads(store, llm, week=week)
    report["stages"]["2_link"] = {"links": [e.get("id") for e in linked]}

    # 3 half-life
    report["stages"]["3_half_life"] = {"proposals": [p["id"] for p in half_life(store)]}

    # 4 principles: contradictions in recent ideas (never twice; proposals for new principles)
    from agent import contradiction
    raised = []
    for idea in week:
        raised += contradiction.check(store, llm, events, idea.get("transcript") or "",
                                      subject_type="thought_seeds", subject_id=idea["id"])
    report["stages"]["4_principles"] = {"contradictions": [r["contradiction"].get("id") for r in raised]}

    # 5 progress
    report["stages"]["5_progress"] = {"nudges": [n["id"] for n in progress_nudges(store)]}

    # 6 debate packs: 5 Socratic questions for each of the 3 most active threads
    packs = []
    for thread in sorted(threads_all(store), key=len, reverse=True)[:3]:
        pack = llm.ask(
            [{"role": "system",
              "content": "Write exactly 5 Socratic questions about these ideas. One line each, no answers."},
             {"role": "user", "content": "<note>" + " | ".join((s.get("transcript") or "")[:100] for s in thread[:5]) + "</note>"}],
            out="QuestionPack", role="night", max_tokens=300) or {}
        lines = list(pack.get("questions") or [])[:5]
        if lines:
            packs.append(store.draft_put(kind="checklist", title="debate pack",
                                         body="\n".join(lines)))
    report["stages"]["6_debate_packs"] = {"packs": [p["id"] for p in packs]}

    # 7 the Morning Whisper
    text, audio_ms = whisper(store, llm, speak=speak)
    store.briefing_put(day=day, text=text, quality="full", source_ids=[], audio_ms=audio_ms)
    events.emit("briefing.ready", {"day": day, "text": text, "audio_ms": audio_ms})
    report["stages"]["7_whisper"] = {"words": len(text.split()), "audio_ms": audio_ms}

    # 8 finish: the day model comes back with the brain; the run log is the report
    report["stages"]["8_finish"] = {"ok": True}
    return report


def threads_all(store):
    groups = {}
    for s in store.seeds() or []:
        groups.setdefault(s.get("thread_id") or "none", []).append(s)
    return [v for k, v in groups.items() if k != "none"] or list(groups.values())
