"""The voice catalog: female voices in Indian English, Hindi and Telugu, three modulations each.

The ids mirror VOICES in clients/desktop-ui/src/core/protocol.ts — UI_IDS below is the
tripwire: change one side and one of the suites goes red.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "services")]

from fakes import FakeSTT, FakeTTS                                   # noqa: E402
from voice import voices                                             # noqa: E402

UI_IDS = ["en_male_michael", "en_in_warm", "en_in_bright", "en_in_calm",
          "hi_warm", "hi_bright", "hi_calm", "te_warm", "te_bright", "te_calm"]


def test_the_catalog_is_the_ui_catalog():
    assert [v.id for v in voices.CATALOG] == UI_IDS
    assert all(v.label and v.language for v in voices.CATALOG)
    assert [d["id"] for d in voices.describe()] == UI_IDS


def test_the_female_modulations_differ():
    warm, bright, calm = (voices.by_id(i) for i in ("hi_warm", "hi_bright", "hi_calm"))
    assert {warm.kokoro_voice, bright.kokoro_voice} == {"hf_alpha", "hf_beta"}  # two female speakers
    assert len({warm.speed, bright.speed, calm.speed}) == 3
    tw, tb, tc = (voices.by_id(i) for i in ("te_warm", "te_bright", "te_calm"))
    assert all(v.engine == "espeak" and v.espeak_lang == "te" for v in (tw, tb, tc))
    assert len({(v.variant, v.pitch, v.wpm) for v in (tw, tb, tc)}) == 3


def test_a_kokoro_voice_reaches_the_model():
    tts = FakeTTS()
    pcm, rate, timings, has = voices.speak(voices.by_id("en_in_warm"), "Hello there", tts)
    assert pcm and has is True
    text, kw = tts.calls[-1]
    assert text == "Hello there" and kw == {"voice": "hf_alpha", "speed": 0.92, "lang": "en-us"}
    voices.speak(voices.by_id("hi_bright"), "नमस्ते", tts)
    assert tts.calls[-1][1] == {"voice": "hf_beta", "speed": 1.06, "lang": "hi"}


def test_an_unknown_voice_falls_back_to_the_default():
    assert voices.by_id("nope") is None and voices.by_id(None) is None
    tts = FakeTTS()
    from fastapi.testclient import TestClient
    from voice.api import create_app
    client = TestClient(create_app(stt=FakeSTT(), tts=tts))
    r = client.post("/v1/voice/speak", json={"text": "Hello", "voice": "not-a-voice"})
    assert r.status_code == 200 and tts.calls[-1][1] == {}          # the plain default voice


def test_the_voice_service_speaks_a_catalog_voice_end_to_end():
    """Telugu through the HTTP surface: real espeak audio, loudness lips, no timings claimed."""
    from fastapi.testclient import TestClient
    from voice.api import create_app
    client = TestClient(create_app(stt=FakeSTT(), tts=FakeTTS()))
    r = client.post("/v1/voice/speak", json={"text": "నమస్తే", "voice": "te_calm"})
    assert r.status_code == 200
    body = r.json()
    assert body["has_timings"] is False and body["audio"] and body["loudness"]
    assert body["sample_rate"] == 22050 and body["audio_ms"] > 200
