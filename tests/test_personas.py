"""Sprint 2: personas, the Boardroom of One, mood lines and the face channel."""
import json

import pytest

from brain.expressions import MOODS, MoodStripper, face
from brain.router import route
from common.config import config

CRITIQUE = {"point": "It will not scale past one shop.", "why": "Every shop has its own prices.", "severity": 4}


def critique_json(**more):
    return json.dumps({**CRITIQUE, **more})


# ---------- routing (section 9.2) ----------
def test_a_named_persona_wins_over_everything():
    cfg = config()
    plan = route("watch", "fatigued", cfg, persona=None, text="Skeptic, what do you think?")
    assert plan.persona == "skeptic" and plan.lane == "fast"          # even on the watch, even when tired
    assert route("laptop", None, cfg, persona="lateral").temperature == 0.9
    assert route("laptop", None, cfg, persona="deadpool").temperature == 0.9
    assert route("laptop", None, cfg, persona="architect").temperature == 0.7


def test_the_watch_and_the_tired_user_stay_with_plain_jarvis():
    cfg = config()
    assert route("watch", None, cfg, text="Should I decide on the design?").persona == "jarvis"   # rule 2 beats 5
    tired = route("laptop", "fatigued", cfg, text="Should I decide on the design?")
    assert tired.persona == "jarvis" and tired.max_tokens == cfg["chat"]["max_answer_tokens"]["phone"]


def test_a_decision_question_opens_the_boardroom():
    for text in ("Should I use SQLite or Postgres?", "What is the trade-off here?", "Help me plan for the launch",
                 "SQLite or Postgres for the shop?", "Which of these two options wins?", "How should this scale?"):
        assert route("laptop", None, cfg=None or config(), text=text).lane == "boardroom"
    assert route("laptop", None, config(), text="hello there").lane == "fast"


def test_an_idea_going_in_circles_gets_deadpool():
    plan = route("laptop", None, config(), text="Which database for the invoice app?", circular=True)
    assert plan.persona == "deadpool" and plan.lane == "fast"


# ---------- the mood line (section 11.3) ----------
def test_the_mood_line_is_believed_only_while_it_can_still_be_one():
    stripper = MoodStripper()
    out = stripper.feed("mood: smi") + stripper.feed("rk\nNice work.")
    assert out == [("mood", "smirk"), ("text", "Nice work.")]
    stripper = MoodStripper()
    assert stripper.feed("mood: nonsense\nhello") == [("text", "mood: nonsense\nhello")]
    stripper = MoodStripper()
    out = stripper.feed("A plain ") + stripper.feed("answer, ")
    assert out == [("text", "A plain "), ("text", "answer, ")]        # no delay for ordinary text
    assert stripper.feed("kept piece by piece.") == [("text", "kept piece by piece.")]
    stripper = MoodStripper()
    assert stripper.feed("mood: smile\nHello") == [("mood", "smile"), ("text", "Hello")]
    assert stripper.close() == []


def test_every_mood_maps_to_a_face_and_personas_keep_their_geometry():
    for mood in MOODS:
        expression, _ = face("jarvis", mood)
        assert expression.lips in ("rest", "smile", "smirk", "purse")
    assert face("skeptic")[0].eyes == "squint_asym" and face("skeptic")[1]["ear_tilt_deg"] == 8
    assert face("deadpool")[0].lips == "smirk" and face("deadpool")[0].eyes == "wink"
    assert face("deadpool")[1]["lip_range"] == 1.3 and face("lateral")[1]["blink_rate"] == 18
    assert face("jarvis", None, "locked")[0].eyes == "closed"
    assert face("jarvis", None, "thinking")[0].eyes == "narrowed"
    assert face("jarvis", None, "speaking")[0].lips == "speak"


# ---------- chat with personas ----------
def test_a_named_persona_answers_in_character_and_gets_its_face(stack):
    stack.ollama.replies = ["mood: eye_roll\nYou already know. Ship the small one."]
    status, lines = stack.chat("Deadpool, which version should I build?")
    kinds = [l["type"] for l in lines]
    assert status == 200 and lines[0]["persona"] == "deadpool"
    assert kinds[0] == "start" and kinds[1] == "mood" and kinds[-1] == "end" and set(kinds[2:-1]) == {"text"}
    end = lines[-1]
    assert end["response"]["persona"] == "deadpool" and "eye_roll" == end["style"]["mood"]
    assert end["response"]["expression_state"]["eyes"] == "eye_roll" and end["style"]["lip_range"] == 1.3
    system = stack.ollama.prompts[-1]["messages"][0]["content"] + stack.ollama.prompts[-1]["messages"][-2]["content"]
    assert "Deadpool" in system and "fourth wall" in system
    assert stack.ollama.prompts[-1]["options"]["temperature"] == 0.9


def test_the_boardroom_answers_after_three_silent_critiques(stack):
    stack.ollama.replies = [critique_json(), critique_json(point="One file is enough.", severity=2),
                            critique_json(point="Try both for a week.", severity=3),
                            "mood: thoughtful\nStart with one screen and SQLite. Ship it by January. Which shop will pilot it?"]
    status, lines = stack.chat("Should I build accounts and sharing into the invoice app?")
    kinds = [l["type"] for l in lines]
    assert status == 200 and lines[0]["lane"] == "boardroom" and lines[0]["persona"] == "jarvis"
    assert kinds[0] == "start" and kinds[1] == "mood" and kinds[-1] == "end" and set(kinds[2:-1]) == {"text"}
    prompts = stack.ollama.prompts[-4:]
    assert len(prompts) == 4                                   # three critiques, then one answer
    for name, p in zip(("Architect", "Skeptic", "Lateral"), prompts[:3]):
        assert name in json.dumps(p["messages"]) and p["options"]["temperature"] == 0.2 and "format" in p
    synthesis = json.dumps(prompts[3]["messages"])
    assert "Private critiques" in synthesis and "One file is enough." in synthesis
    assert "Do not mention the critics" in synthesis
    assert lines[-1]["response"]["text"].startswith("Start with one screen")


def test_a_broken_critique_is_retried_with_the_problem_and_then_fails(stack):
    stack.ollama.replies = ["not json", "still not json"]
    status, error = stack.chat("Should I decide between the two designs?")
    assert status == 502 and "broken reply twice" in error["message"]
    assert "corrected JSON" in stack.ollama.prompts[-1]["messages"][-1]["content"]


def test_the_watch_keeps_one_sentence_even_for_deadpool(stack):
    stack.ollama.replies = ["mood: smirk\nShip the small one. Ignore the rest. Seriously, all of it. Never speak of it again."]
    status, lines = stack.chat("Deadpool, what now?", device="watch")
    text = lines[-1]["response"]["text"]
    assert len(text) <= 120 and text.count(".") == 1 and lines[-1]["response"]["device_tier"] == "watch"


def test_an_idea_touched_on_three_days_still_unstarted_gets_deadpool(stack):
    stack.mem("POST", "ideas", {"text": "The invoice app needs accounts and sharing someday"})
    stack.settle()
    with stack.memory_app.state.vault.tx() as db:
        idea = db.execute("SELECT id FROM thought_seeds").fetchone()["id"]
        device = db.execute("SELECT id FROM devices LIMIT 1").fetchone()["id"]
        for n, day in enumerate(("2026-12-10", "2026-12-14", "2026-12-20")):
            db.execute("INSERT INTO ops (op_id, device_id, hlc, entity, entity_id, fields, received_at) "
                       "VALUES (?,?,?,?,?,?,?)",
                       (f"op-{n}", device, f"000000000000{n}-0000-{device}", "thought_seeds", idea,
                        "{}", f"{day}T10:00:00.000Z"))
    stack.ollama.replies = ["mood: eye_roll\nThree days, same loop. Ship one screen and be done."]
    status, lines = stack.chat("What about accounts for the invoice app?")
    assert status == 200 and lines[0]["persona"] == "deadpool"          # rule 4, before any debate


# ---------- the face channel (section 15) ----------
def test_the_face_channel_takes_the_host_report(locked_stack):
    from fastapi.testclient import TestClient
    from brain.api import create_app
    app = create_app(locked_stack.ollama.url, locked_stack.memory.url)
    with TestClient(app) as client:
        with client.websocket_connect("/v1/events") as wire:
            first, second = wire.receive_json(), wire.receive_json()
            assert first["type"] == "state.expression" and second["type"] == "model.status"
            wire.send_json({"type": "host.heartbeat", "payload": {
                "at": "2026-12-22T10:00:00Z", "idle_seconds": 5, "on_ac": True, "gpu_temp_c": 41, "gpu_used_mb": 900}})
            wire.send_json({"type": "ping"})
            assert wire.receive_json()["type"] == "pong"
        report = client.get("/internal/v1/host").json()
        assert report["on_ac"] is True and report["gpu_used_mb"] == 900
        assert client.post("/v1/chat", json={"text": "hi"}).status_code in (200, 423)   # the channel is not in its way
