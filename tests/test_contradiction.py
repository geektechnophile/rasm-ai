"""Sprint 4: the contradiction detector (section 8.7) and its test set (section 17.2).

The set has 20 real contradictions and 20 that only look like one. Each case says what a
good judge answers for that pair and what the detector must then do — so the pipeline under
test is retrieval at 0.45, the 0.70 confidence cut, the quote check and the never-twice
rule. The model's own judgment is the laptop's question.
"""
import json
from pathlib import Path

import pytest

from agent import contradiction
from agent.jobs import Agent
from agent.store import Events, Llama, Store

SET = json.loads((Path(__file__).parent / "sets" / "contradictions.json").read_text())


@pytest.fixture
def detector(stack, tmp_path):
    store, llm, events = Store(stack.memory.url), Llama(stack.brain.url), Events(stack.brain.url)
    for p in SET["principles"]:
        r = stack.mem("POST", "principles", {"statement": p["statement"], "kind": p["kind"],
                                             "domain": p["domain"], "rationale": ""})
        assert r.status_code == 200, r.text

    # What a good model answers per pair: the fixture's own judge for its case, unrelated otherwise.
    table = {}
    for case in SET["cases"]:
        for p in SET["principles"]:
            if case["judge"]["quote_old"] in p["statement"] or case["on"] == p["id"]:
                table[(case["statement"], p["statement"])] = case["judge"]

    def fake_judge(llm, statement, principle):
        clean = principle.split(" Because: ")[0].strip()       # live_text adds the rationale tail
        return table.get((statement, clean),
                         {"relation": "unrelated", "confidence": 0.9,
                          "quote_new": "a", "quote_old": "b", "explanation": "different topics"})

    return {"store": store, "llm": llm, "events": events, "judge": fake_judge,
            "stack": stack, "tmp": tmp_path}


def test_the_40_case_set(detector, monkeypatch):
    monkeypatch.setattr(contradiction, "judge_pair", detector["judge"])
    found, false_alarms = [], []
    for i, case in enumerate(SET["cases"]):
        raised = contradiction.check(detector["store"], detector["llm"], detector["events"],
                                     case["statement"], subject_type="message", subject_id=f"case{i}")
        if case["expect"] == "raised":
            found.append(1 if raised else 0)
        elif raised:
            false_alarms.append(1)
    assert sum(found) >= 16, f"found only {sum(found)} of 20"
    assert sum(false_alarms) <= 2, f"{sum(false_alarms)} false alarms"


def test_the_same_pair_is_never_raised_twice(detector, monkeypatch):
    monkeypatch.setattr(contradiction, "judge_pair", detector["judge"])
    first = contradiction.check(detector["store"], detector["llm"], detector["events"],
                                SET["cases"][0]["statement"], subject_type="message", subject_id="fixed")
    second = contradiction.check(detector["store"], detector["llm"], detector["events"],
                                 SET["cases"][0]["statement"], subject_type="message", subject_id="fixed")
    assert first and not second                          # unless the principle changes (8.7)


def test_the_pushback_quotes_the_date_and_their_own_words(detector, monkeypatch):
    monkeypatch.setattr(contradiction, "judge_pair", detector["judge"])
    raised = contradiction.check(detector["store"], detector["llm"], detector["events"],
                                 SET["cases"][0]["statement"], subject_type="message", subject_id="words")
    assert raised and "you wrote" in raised[0]["pushback"] and SET["cases"][0]["judge"]["quote_old"] \
        in raised[0]["pushback"]


def test_the_owner_decides_and_a_new_version_stays(detector, monkeypatch):
    monkeypatch.setattr(contradiction, "judge_pair", detector["judge"])
    raised = contradiction.check(detector["store"], detector["llm"], detector["events"],
                                 SET["cases"][0]["statement"], subject_type="message", subject_id="decide")
    cid = raised[0]["contradiction"]["id"]
    result = contradiction.decide(detector["store"], cid, "dismiss")
    assert result["state"] == "dismissed"
    rows = detector["store"].contradictions(subject_id="decide")
    assert rows[0]["state"] == "dismissed"


def test_the_deadpool_review_gives_one_step(detector):
    class _Llama:
        def ask(self, *a, **k):
            return "Ship the smallest version of it by Friday. Nice cape."
    text = contradiction.deadpool_review(_Llama(), "the idea again")
    assert "Friday" in text and len(text) < 400
