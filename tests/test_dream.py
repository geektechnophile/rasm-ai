"""Sprint 4: the dream cycle (section 8.6) — links, half-life, the Morning Whisper."""
import json

import pytest

from agent import contradiction, dream_cycle
from agent.store import Events, Llama, Store

SEED_ONE = "The invoice app needs a faster export for the accountant every Friday."
SEED_TWO = "The invoice app export is slow for the accountant; make it faster."


@pytest.fixture
def night(stack, tmp_path):
    store, llm, events = Store(stack.memory.url), Llama(stack.brain.url), Events(stack.brain.url)
    first = stack.mem("POST", "ideas", {"text": SEED_ONE}).json()["id"]
    second = stack.mem("POST", "ideas", {"text": SEED_TWO}).json()["id"]
    store.apply("seed_edit", id=second, changes={"captured_at": "2026-12-19T09:00:00.000Z",
                                                 "last_touched_at": "2026-12-19T09:00:00.000Z"})
    class _Judge:
        def __call__(self, llm, statement, principle):
            return {"relation": "unrelated", "confidence": 0.9, "quote_new": "a", "quote_old": "b",
                    "explanation": "different topics"}
    return {"store": store, "llm": llm, "events": events, "stack": stack,
            "tmp": tmp_path, "seeds": [first, second], "judge": _Judge()}


def test_the_dream_links_a_cross_day_thread_and_whispers(night, monkeypatch):
    monkeypatch.setattr(contradiction, "judge_pair", night["judge"])
    stack = night["stack"]
    stack.ollama.replies = [
        json.dumps({"title": "Faster export", "domain": "professional", "tags": ["invoice"],
                    "idea": "A faster export.", "why_it_matters": "The accountant waits.",
                    "open_questions": ["Format?"], "next_step": "Time the current export."}),
        json.dumps({"title": "Slow export", "domain": "professional", "tags": ["invoice"],
                    "idea": "The export is slow.", "why_it_matters": "Fridays hurt.",
                    "open_questions": ["Why slow?"], "next_step": "Profile it."}),
        json.dumps({"related": True, "reason": "the same slow export", "confidence": 0.9}),
        json.dumps({"related": True, "reason": "the same slow export", "confidence": 0.9}),
        json.dumps({"questions": ["What blocks the export?", "Who waits for it?",
                                  "What is the smallest fix?", "How would we measure it?",
                                  "What would we cut?"]}),
        "You have two open loops about the invoice export. The export thread is the strongest "
        "one this week. What would the smallest faster export look like?",
    ]
    data = night["tmp"] / "agent"
    report = dream_cycle.dream(night["store"], night["llm"], night["events"],
                               data_dir=str(data), speak=lambda text: {"audio_ms": 30_000})

    assert report["stages"]["2_link"]["links"]                    # at least one cross-day thread
    assert report["stages"]["7_whisper"]["words"] <= 105
    briefing = night["store"].briefing(report["day"])
    assert briefing["quality"] == "full" and briefing["audio_ms"] == 30_000
    assert dream_cycle.already_ran(str(data), report["day"])
    again = dream_cycle.dream(night["store"], night["llm"], night["events"], data_dir=str(data))
    assert again["already_ran"]                                   # one run per night


def test_the_dream_changes_nothing_on_its_own(night, monkeypatch):
    monkeypatch.setattr(contradiction, "judge_pair", night["judge"])
    stack = night["stack"]
    before_goals = night["store"].goals()
    before_principles = night["store"].principles()
    stack.ollama.replies = [json.dumps({"title": "T", "domain": "professional", "tags": [],
                                        "idea": "i", "why_it_matters": None, "open_questions": [],
                                        "next_step": None})] * 2 + [
        json.dumps({"related": False, "reason": "", "confidence": 0.1}),
        json.dumps({"related": False, "reason": "", "confidence": 0.1}),
        json.dumps({"questions": ["a?", "b?", "c?", "d?", "e?"]}),
        "One line whisper.",
    ]
    dream_cycle.dream(night["store"], night["llm"], night["events"],
                      data_dir=str(night["tmp"] / "again"), speak=lambda text: {"audio_ms": 10_000})
    assert night["store"].goals() == before_goals
    assert night["store"].principles() == before_principles


def test_the_basic_briefing_needs_no_model(night):
    text = dream_cycle.basic_briefing(night["store"])
    assert "open ideas" in text and "night run" in text


def test_the_whisper_is_shortened_once_then_cut_at_a_sentence(night):
    class _Long:
        def ask(self, *a, **k):
            return (" ".join(f"word{i}." for i in range(160)))

    text, audio_ms = dream_cycle.whisper(night["store"], _Long(),
                                         speak=lambda text: {"audio_ms": 60_000})
    assert len(text.split()) <= 105                             # shortened once, then cut at a sentence
    assert text.rstrip().endswith(".")


def test_the_half_life_offers_five_proposals_at_most():
    class _Store:
        def __init__(self):
            self.made = []
        def stale(self):
            return [{"id": f"s{i}", "idle_days": 30 + i * 20} for i in range(8)]
        def proposal_put(self, **p):
            self.made.append(p)
            return {"id": f"p{len(self.made)}", **p}

    store = _Store()
    proposals = dream_cycle.half_life(store)
    assert len(proposals) == 5
    actions = {p["action"] for p in proposals}
    assert actions <= {"revive", "archive"}
