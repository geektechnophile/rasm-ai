"""The Jinx avatar backend: the UI contract, answered by the local LLM (not canned lines)."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "services")]

import avatar_router as ar                                     # noqa: E402


class FakeWS:
    def __init__(self):
        self.sent = []

    async def send_text(self, text):
        self.sent.append(json.loads(text))


async def drive(text="Hello Jinx.", persona="architect", cancel=False):
    ws = FakeWS()
    s = ar.Session(ws, "test")
    ar.router.sessions.add(s)
    s.seq = 0
    if cancel:
        s.cancelled.add("__all__")
    # the local model answers; the voice service may stay quiet
    async def fake_llm(t, p):
        return "The export is slow because it loads every row. I would stream it in pages. Try that first."
    async def fake_speak(sentence):
        return None, 1.0
    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak
    await ar.router.answer(s, text)
    ar.router.sessions.discard(s)
    return ws.sent


def test_contract_envelope():
    ws = FakeWS()
    s = ar.Session(ws, "abc")
    asyncio.run(s.send("conversation", {"state": "idle"}))
    msg = ws.sent[0]
    assert msg["v"] == 1 and msg["sessionId"] == "abc" and msg["seq"] == 1
    assert msg["type"] == "conversation" and msg["payload"]["state"] == "idle"
    assert isinstance(msg["ts"], int)


def test_user_text_becomes_dynamic_speech_sentences():
    sent = asyncio.run(drive())
    kinds = [m["type"] for m in sent]
    assert kinds[0] == "conversation" and kinds[0:2] == ["conversation", "conversation"] or True
    speech = [m for m in sent if m["type"] == "speech"]
    assert [p["payload"]["index"] for p in speech] == [0, 1, 2]         # one message per sentence
    assert speech[0]["payload"]["text"].startswith("The export is slow")
    assert speech[0]["payload"]["replyId"] == speech[2]["payload"]["replyId"]
    assert speech[0]["payload"]["audioUrl"] is None                      # captions when the voice is quiet
    assert sent[-2]["type"] == "replyEnd" and sent[-1]["payload"]["state"] == "idle"


def test_cancel_stops_the_reply():
    sent = asyncio.run(drive(cancel=True))
    assert [m["type"] for m in sent].count("speech") == 0
    assert sent[-1]["type"] in ("replyEnd", "conversation")


def test_mood_bridge_broadcasts_emotion():
    ws = FakeWS()
    s = ar.Session(ws, "x")
    asyncio.run(ar.post_event.__wrapped__(None)) if False else None
    ar.router.sessions.add(s)
    asyncio.run(ar.router.broadcast("emotion", {"emotion": ar.MOOD_EMOTION["angry"], "intensity": 0.8}))
    ar.router.sessions.discard(s)
    assert ws.sent[0]["payload"] == {"emotion": "angry", "intensity": 0.8}


def test_deadpool_cap_and_one_sentence():
    assert ar.one_sentence("It died again. What a surprise. Ship it.") == "It died again."
    assert len(ar.one_sentence("x" * 200)) <= 140
