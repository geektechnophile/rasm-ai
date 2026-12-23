"""The Jinx avatar backend: the UI contract, answered by the local LLM (not canned lines)."""
import asyncio
import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "services")]

from starlette.websockets import WebSocketDisconnect             # noqa: E402

import avatar_router as ar                                     # noqa: E402


class FakeWS:
    def __init__(self, incoming=()):
        self.sent = []
        self.incoming = [json.dumps(m) for m in incoming]

    async def accept(self):
        pass

    async def send_text(self, text):
        self.sent.append(json.loads(text))

    async def receive_text(self):
        if not self.incoming:
            raise WebSocketDisconnect(1000)
        return self.incoming.pop(0)


class FakeResp:
    def __init__(self, data, content_type="application/json"):
        self._data = data
        self.status_code = 200
        self.headers = {"content-type": content_type}

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


class FakeHttp:
    """Stands in for the voice service: speak gives a sound chunk, transcribe gives words."""

    def __init__(self):
        self.calls = []

    async def post(self, url, json=None):
        self.calls.append((url, json))
        if url.endswith("/speak"):
            pcm = b"\x01\x00" * 160
            return FakeResp({"audio": base64.b64encode(pcm).decode(), "sample_rate": 16000,
                             "audio_ms": 10, "lips": [{"shape": "open", "at_ms": 0, "dur_ms": 10}],
                             "loudness": [], "has_timings": True})
        return FakeResp({"text": "open the pod bay doors", "energy": {}, "duration_ms": 900})


async def drive(text="Hello Jinx.", persona="architect", cancel=False, history=()):
    ws = FakeWS()
    s = ar.Session(ws, "test")
    s.history = list(history)
    ar.router.sessions.add(s)
    s.seq = 0
    if cancel:
        s.cancelled.add("__all__")
    seen = {}

    # the local model answers; the voice service may stay quiet
    async def fake_llm(t, p, h=()):
        seen["prompt"], seen["persona"], seen["history"] = t, p, list(h)
        return "The export is slow because it loads every row. I would stream it in pages. Try that first."

    async def fake_speak(sentence, base="", voice=None):
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak
    ar.router.use_persona(persona)
    await ar.router.answer(s, text)
    ar.router.sessions.discard(s)
    return ws.sent, s, seen


def test_contract_envelope():
    ws = FakeWS()
    s = ar.Session(ws, "abc")
    asyncio.run(s.send("conversation", {"state": "idle"}))
    msg = ws.sent[0]
    assert msg["v"] == 1 and msg["sessionId"] == "abc" and msg["seq"] == 1
    assert msg["type"] == "conversation" and msg["payload"]["state"] == "idle"
    assert isinstance(msg["ts"], int)


def test_user_text_becomes_dynamic_speech_sentences():
    sent, s, seen = asyncio.run(drive())
    speech = [m for m in sent if m["type"] == "speech"]
    assert [p["payload"]["index"] for p in speech] == [0, 1, 2]         # one message per sentence
    assert speech[0]["payload"]["text"].startswith("The export is slow")
    assert speech[0]["payload"]["replyId"] == speech[2]["payload"]["replyId"]
    assert speech[0]["payload"]["audioUrl"] is None                      # captions when the voice is quiet
    assert sent[-2]["type"] == "replyEnd" and sent[-1]["payload"]["state"] == "idle"
    assert "Hello Jinx." in seen["prompt"]                               # the model saw the words


def test_user_text_is_not_echoed_as_a_transcript():
    """The UI already shows what the user typed — echoing it paints the bubble twice."""
    sent, s, seen = asyncio.run(drive())
    assert [m for m in sent if m["type"] == "transcript"] == []


def test_faces_follow_the_words():
    assert ar.emotion_for("Haha, that is so funny!") == "laughing"
    assert ar.emotion_for("I am sorry, we lost the file.") == "sad"
    assert ar.emotion_for("Amazing! This is brilliant!") == "excited"
    assert ar.emotion_for("Plain answer.") == "neutral"


def test_persona_switches_the_model_prompt():
    assert ar.router.use_persona("deadpool") == "deadpool"
    assert ar.router.use_persona("not-a-persona") == "deadpool"        # unknown keeps the current one
    sent, s, seen = asyncio.run(drive(persona="deadpool"))
    assert seen["persona"] == "deadpool"
    ar.router.use_persona("architect")


def test_history_reaches_the_model_and_grows():
    sent, s, seen = asyncio.run(drive(history=[{"role": "user", "content": "earlier"},
                                               {"role": "assistant", "content": "before"}]))
    assert [h["role"] for h in seen["history"]] == ["user", "assistant"]
    assert seen["history"][0]["content"] == "earlier"                     # the old turns reached the model
    assert s.history[0]["content"] == "earlier" and s.history[-1]["role"] == "assistant"


def test_commands_move_the_body_before_the_mouth():
    sent, s, seen = asyncio.run(drive(text="walk to the kitchen"))
    kinds = [m["type"] for m in sent]
    assert "posture" in kinds
    move = next(m for m in sent if m["type"] == "posture")
    assert move["payload"]["posture"] == "walking"
    assert kinds.index("posture") < kinds.index("speech")                # the body moves first
    assert "walking" in seen["prompt"]


def test_stop_brings_the_body_back():
    sent, s, seen = asyncio.run(drive(text="stop"))
    moves = [(m["type"], m["payload"]) for m in sent if m["type"] in ("posture", "gesture")]
    assert ("posture", {"posture": "standing"}) in moves
    assert ("gesture", {"name": "stopPalm"}) in moves


def test_stop_only_stops_the_current_reply():
    """Pressing Stop must not silence the session forever — the next turn speaks again."""
    msgs = [{"type": "userText", "text": "first"},
            {"type": "cancel", "reason": "button"},
            {"type": "userText", "text": "second"}]
    ws = FakeWS(msgs)

    async def fake_llm(t, p, h=()):
        return "Beta one. Beta two. Beta three." if "second" in t else "Alpha one. Alpha two."

    async def fake_speak(sentence, base="", voice=None):
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak

    async def run():
        await ar.avatar_ws(ws)
        await asyncio.sleep(0.1)                    # let the answer tasks finish

    asyncio.run(run())
    texts = [m["payload"]["text"] for m in ws.sent if m["type"] == "speech"]
    assert texts.count("Beta one.") == 1 and texts.count("Beta three.") == 1   # the new turn spoke fully


def test_cancel_stops_the_reply():
    sent, s, seen = asyncio.run(drive(cancel=True))
    assert [m["type"] for m in sent].count("speech") == 0
    assert sent[-1]["type"] in ("replyEnd", "conversation")


def test_voice_chunk_becomes_wav_with_visemes():
    router = ar.Router()
    router.http = FakeHttp()
    url, dur, vis = asyncio.run(router.speak("Hello there", "http://127.0.0.1:8765"))
    assert url and url.startswith("http://127.0.0.1:8765/audio/") and url.endswith(".wav")
    assert abs(dur - 0.01) < 0.001
    assert vis == [["AA", 0.0, 0.01]]                                    # 'open' mouth -> AA, in seconds
    aid = url.rsplit("/", 1)[-1][:-4]
    wav = router.audio[aid]
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE" and wav[36:40] == b"data"
    assert len(wav) == 44 + 320                                          # header + 160 s16 samples


def test_audio_is_served_with_cors():
    ar.router.audio["x"] = b"RIFFdata"
    req = type("R", (), {"path_params": {"id": "x"}})()
    resp = asyncio.run(ar.get_audio(req))
    del ar.router.audio["x"]
    assert resp.headers["access-control-allow-origin"] == "*"
    assert resp.media_type == "audio/wav"


def test_microphone_audio_is_transcribed_and_answered():
    ws = FakeWS()
    s = ar.Session(ws, "t")
    ar.router.sessions.add(s)

    async def fake_llm(t, p, h=()):
        return "Sure, opening the pod bay doors now."

    async def fake_speak(sentence, base="", voice=None):
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak
    ar.router.http = FakeHttp()
    asyncio.run(ar.router.hear(s, base64.b64encode(b"\x00" * 320).decode()))
    ar.router.sessions.discard(s)
    kinds = [m["type"] for m in ws.sent]
    assert kinds[:2] == ["transcript", "conversation"]
    assert ws.sent[0]["payload"] == {"text": "open the pod bay doors", "final": True}
    assert "speech" in kinds and "replyEnd" in kinds


def test_the_voice_service_chunk_parses_into_wav_and_visemes():
    from voice.demo import DemoTTS
    from voice.tts import chunk
    sound, rate, tim = DemoTTS().speak("Hello there friends")
    wav, dur, vis = ar.parse_speech_chunk(chunk("Hello there friends", tim, sound, rate, True), "http://x:1")
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    assert dur > 0.3 and vis
    assert vis[0][0] in ar.SHAPE_VISEME.values()
    assert all(a < b < 30 for v in vis for a, b in [(v[1], v[2])])      # seconds, ordered


def test_greet_speaks_first_once_per_session():
    ws = FakeWS()
    s = ar.Session(ws, "g")
    ar.router.sessions.add(s)
    ar.router.last_greet = 0.0

    async def fake_llm(t, p, h=()):
        return "Hey, you're back."

    async def fake_speak(sentence, base="", voice=None):
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak
    asyncio.run(ar.router.greet(s))
    asyncio.run(ar.router.greet(s))
    ar.router.sessions.discard(s)
    assert [m["type"] for m in ws.sent].count("speech") == 1
    ar.router.last_greet = 0.0


def test_greet_stays_quiet_when_the_user_spoke_first():
    ws = FakeWS()
    s = ar.Session(ws, "g2")
    s.history = [{"role": "user", "content": "hello?"}]                  # they are already talking
    ar.router.sessions.add(s)
    ar.router.last_greet = 0.0

    async def fake_llm(t, p, h=()):
        return "Welcome aboard."

    async def fake_speak(sentence, base="", voice=None):
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak
    asyncio.run(ar.router.greet(s))
    ar.router.sessions.discard(s)
    assert [m["type"] for m in ws.sent].count("speech") == 0
    ar.router.last_greet = 0.0


def test_mood_bridge_broadcasts_emotion():
    ws = FakeWS()
    s = ar.Session(ws, "x")
    ar.router.sessions.add(s)
    asyncio.run(ar.router.broadcast("emotion", {"emotion": ar.MOOD_EMOTION["angry"], "intensity": 0.8}))
    ar.router.sessions.discard(s)
    assert ws.sent[0]["payload"] == {"emotion": "angry", "intensity": 0.8}


def test_deadpool_cap_and_one_sentence():
    assert ar.one_sentence("It died again. What a surprise. Ship it.") == "It died again."
    assert len(ar.one_sentence("x" * 200)) <= 140


def test_actions_for_words():
    assert ar.actions_for("please walk")[0] == ("posture", "walking")
    assert ("gesture", "wave") in ar.actions_for("wave at them")
    assert ar.actions_for("what is the capital of france") == []


def test_use_voice_is_tolerant_and_normalised():
    assert ar.router.use_voice("te_bright") == "te_bright"
    assert ar.router.use_voice("  HI_WARM ") == "hi_warm"
    assert ar.router.use_voice("") is None and ar.router.use_voice(None) is None
    assert ar.router.use_voice("x" * 200) == "x" * 64                  # junk stays short


def test_the_hello_voice_reaches_the_voice_service():
    """hello carries the chosen voice; every speech request asks the voice service for it."""
    msgs = [{"type": "hello", "voice": "hi_warm"}, {"type": "userText", "text": "Hi"}]
    ws = FakeWS(msgs)
    asked = []

    async def fake_llm(t, p, h=()):
        return "Namaste! One. Two."

    async def fake_speak(sentence, base="", voice=None):
        asked.append(voice)
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak

    async def run():
        await ar.avatar_ws(ws)
        await asyncio.sleep(0.1)                    # let the answer tasks finish

    asyncio.run(run())
    assert asked and all(v == "hi_warm" for v in asked)


def test_the_voice_command_switches_the_next_turns():
    msgs = [{"type": "voice", "voice": "te_calm"}, {"type": "userText", "text": "Hi"}]
    ws = FakeWS(msgs)
    asked = []

    async def fake_llm(t, p, h=()):
        return "One. Two."

    async def fake_speak(sentence, base="", voice=None):
        asked.append(voice)
        return None, 1.0, []

    ar.router.llm_reply, ar.router.speak = fake_llm, fake_speak

    async def run():
        await ar.avatar_ws(ws)
        await asyncio.sleep(0.1)

    asyncio.run(run())
    assert asked and all(v == "te_calm" for v in asked)
