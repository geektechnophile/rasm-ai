"""Sprint 3: the voice path — end of speech, energy, lip shapes, barge-in (section 11)."""
import base64

import numpy as np
from fastapi.testclient import TestClient

from fakes import FakeSTT, FakeTTS
from voice.api import create_app
from voice.lip import shape_for, shapes_from_loudness, shapes_from_timings
from voice.prosody import analyse, energy, is_late

SILENCE = b"\x00\x00" * 1600                      # 100 ms of quiet
VOICE = (6000 * np.sin(2 * np.pi * 220 * np.arange(1600) / 16000)).astype("<i2").tobytes()


def client(stack, **kw):
    return TestClient(create_app(stt=kw.pop("stt", FakeSTT()), tts=kw.pop("tts", FakeTTS()),
                                 memory_url=stack.memory.url))


# ---------- the pieces ----------
def test_the_energy_score_reads_pace_pauses_and_the_hour():
    cfg = {"fatigue_on": 0.60, "scattered_ratio": 1.25}
    base = {"wpm": 145, "pause_share": 0.20, "pitch_sd": 2.5}
    assert energy(200, 0.15, 3.0, False, base, cfg)["mood_hint"] == "scattered"
    tired = energy(90, 0.45, 1.0, True, base, cfg)
    assert tired["mood_hint"] == "fatigued" and tired["fatigue_score"] >= 0.60
    assert energy(145, 0.15, 2.5, False, base, cfg)["mood_hint"] == "focused"
    assert is_late("2026-12-22T23:10:00Z", ["22:30", "05:00"]) and is_late("2026-12-22T04:00:00Z", ["22:30", "05:00"])
    assert not is_late("2026-12-22T18:00:00Z", ["22:30", "05:00"])


def test_a_sound_is_measured_not_guessed():
    pcm = VOICE * 8 + SILENCE * 8                     # 0.8 s speech then 0.8 s silence
    wpm, pause_share, pitch_sd = analyse(pcm, 16000, "four words right here")
    assert 0.35 <= pause_share <= 0.7 and wpm > 0 and pitch_sd >= 0
    assert analyse(b"", 16000, "") == (0.0, 0.0, 0.0)


def test_the_eight_mouth_shapes_follow_the_sounds():
    assert shape_for("p") == "closed" and shape_for("f") == "teeth" and shape_for("l") == "tongue"
    assert shape_for("s") == "wide" and shape_for("a") == "open" and shape_for("o") == "round"
    assert shape_for("k") == "relaxed"
    moves = shapes_from_timings([("h", 0.0, 0.06), ("e", 0.06, 0.14), ("e", 0.14, 0.2), ("", 0.2, 0.3)])
    assert [m["shape"] for m in moves] == ["relaxed", "wide", "rest"]      # one "e" run, then silence
    assert moves[1]["at_ms"] == 60 and moves[1]["dur_ms"] == 140
    moves, loudness = shapes_from_loudness(VOICE * 8 + SILENCE * 8, 16000)
    assert loudness and moves[0]["shape"] in ("open", "relaxed") and moves[-1]["shape"] == "rest"


# ---------- the service ----------
def test_transcript_comes_back_with_its_energy(stack):
    with client(stack) as app:
        r = app.post("/v1/voice/transcribe", json={"pcm": base64.b64encode(VOICE * 16).decode(),
                                                   "sample_rate": 16000})
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "I finished the invoice app screen today."
    assert body["energy"]["mood_hint"] in ("neutral", "focused", "scattered", "fatigued")
    assert body["duration_ms"] == 1600


def test_speech_has_lips_with_it_and_they_follow_the_audio_clock(stack):
    with client(stack) as app:
        timed = app.post("/v1/voice/speak", json={"text": "Hello there"}).json()
        flat = client(stack, tts=FakeTTS(has_timings=False))
        with flat as loud_app:
            loud = loud_app.post("/v1/voice/speak", json={"text": "Hello there"}).json()
    assert timed["has_timings"] and timed["lips"][0]["shape"] == "relaxed"
    assert timed["lips"][1]["shape"] == "wide" and timed["audio_ms"] > 0 and not timed["loudness"]
    assert not loud["has_timings"] and loud["loudness"] and loud["lips"]


def test_the_stream_hears_one_utterance_and_speaks_sentences(stack):
    stt = FakeSTT()
    stt.script = ["I shipped the invoice screen today. It took two hours."]
    with client(stack, stt=stt) as app:
        with app.websocket_connect("/v1/voice/stream") as wire:
            for _ in range(4):
                wire.send_json({"type": "audio", "pcm": base64.b64encode(VOICE).decode()})
            assert wire.receive_json()["type"] == "speech.start"
            for _ in range(8):                       # 0.7 s of silence ends the utterance
                wire.send_json({"type": "audio", "pcm": base64.b64encode(SILENCE).decode()})
            heard = wire.receive_json()
            assert heard["type"] == "transcript.final" and "invoice" in heard["text"]
            assert heard["energy"]["pace_wpm"] > 0
            wire.send_json({"type": "speak", "text": "Well done."})
            chunk, end = wire.receive_json(), wire.receive_json()
            assert chunk["type"] == "tts.chunk" and chunk["audio"] and chunk["lips"]
            assert end["type"] == "tts.end"


def test_talking_over_jarvis_stops_it_at_once(stack):
    with client(stack) as app:
        with app.websocket_connect("/v1/voice/stream") as wire:
            wire.send_json({"type": "speak", "text": "this is a long sentence that keeps on going for a while"})
            assert wire.receive_json()["type"] == "tts.chunk"
            assert wire.receive_json()["type"] == "tts.end"     # the sound is made; it is still playing
            for _ in range(3):                       # 0.25 s of the user talking (100 ms frames)
                wire.send_json({"type": "audio", "pcm": base64.b64encode(VOICE).decode()})
            assert wire.receive_json()["type"] == "barge_in"


def test_an_empty_transcript_is_an_error_with_its_own_code(stack):
    with client(stack, stt=FakeSTT(text="   ")) as app:
        r = app.post("/internal/v1/transcribe", json={"pcm": base64.b64encode(SILENCE).decode()})
    assert r.status_code == 422 and r.json()["error"]["code"] == "E_VALIDATION"
