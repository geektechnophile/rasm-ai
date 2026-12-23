"""The voice service: speech in, speech out, and the energy between (design document, section 11.1).

The desktop app records and plays (containers cannot open a microphone); this service hears the
end of speech after 0.7 s of silence, turns it into text with the energy score of section 11.2,
and turns each sentence back into sound with its lip shapes. Talking over JARVIS for 0.25 s
stops it.
"""
import asyncio
import base64
import contextlib
import os
import time
from datetime import datetime, timezone

import httpx
from fastapi import WebSocket, WebSocketDisconnect

from common import contracts as c
from common.config import config
from common.errors import Fault
from common.service import make_app

from voice import prosody, voices
from voice.stt import WhisperSTT
from voice.tts import KokoroTTS, chunk

SAMPLE_RATE = 16_000                     # what the desktop app sends: 16 kHz mono s16le


class Ear:
    """The end of one utterance: `end_of_speech_ms` of silence after the voice began."""
    def __init__(self, end_of_speech_ms=700, barge_in_ms=250, frame_ms=100):
        self.end_ms, self.barge_ms_limit, self.frame_ms = end_of_speech_ms, barge_in_ms, frame_ms
        self.reset()

    def reset(self):
        self.pcm, self.speaking, self.silent_ms, self.barge_ms = bytearray(), False, 0, 0

    def feed(self, frame, dur_ms=None):
        """Returns "speech_start", "end" or None, and keeps the sound for transcription."""
        voiced = _voiced(frame)
        if not self.speaking:
            if voiced:
                self.speaking = True
                self.pcm += frame
                return "speech_start"
            return None
        self.pcm += frame
        self.silent_ms = 0 if voiced else self.silent_ms + (dur_ms or self.frame_ms)
        if self.silent_ms >= self.end_ms:
            return "end"
        return None

    def over(self, frame):
        """While JARVIS talks: True once the user has talked over it for `barge_in_ms`."""
        self.barge_ms = self.barge_ms + self.frame_ms if _voiced(frame) else 0
        return self.barge_ms >= self.barge_ms_limit


def _voiced(frame):
    import numpy as np
    sound = np.frombuffer(frame, dtype="<i2")
    if not len(sound):
        return False
    return float(np.sqrt((sound.astype(np.float32) ** 2).mean())) > 400     # above the noise floor


def create_app(stt=None, tts=None, memory_url=None):
    cfg = config()
    models = os.environ.get("MODELS_DIR", "/models")
    if os.environ.get("VOICE_FAKE") == "1":              # the sandbox demo; never set on the laptop
        from voice.demo import DemoSTT, DemoTTS
        stt, tts = stt or DemoSTT(), tts or DemoTTS()
    stt = stt or WhisperSTT(models, **{k: cfg["models"]["stt"][k] for k in ("compute_type", "threads")})
    tts = tts or KokoroTTS(models, voice=cfg["models"]["tts"]["voice"])
    memory = httpx.AsyncClient(base_url=memory_url or os.environ.get("MEMORY_URL", "http://memory:8000"),
                               timeout=30, trust_env=False)

    def to_text(pcm):
        text, words = stt.transcribe(bytes(pcm), SAMPLE_RATE)
        return text, words

    async def the_energy(pcm, text):
        at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        wpm, pause_share, pitch_sd = prosody.analyse(bytes(pcm), SAMPLE_RATE, text)
        base = cfg["energy"]["defaults"]                # fixed values stand in until there are 20 samples
        with contextlib.suppress(httpx.HTTPError):
            r = await memory.get("/internal/v1/energy/baseline")
            if r.is_error:
                raise Fault("E_BUSY", "The memory service is not answering.")
            base = r.json()
        state = prosody.energy(wpm, pause_share, pitch_sd,
                               prosody.is_late(at, cfg["energy"]["late_night"]), base, cfg["energy"])
        with contextlib.suppress(httpx.HTTPError):
            await memory.post("/internal/v1/energy/sample",
                              json={"at": at, "wpm": round(wpm, 1), "pause_share": round(pause_share, 3),
                                    "pitch_sd": round(pitch_sd, 2)})
        return c.EnergyState(**state)

    async def transcribe_body(pcm):
        text, _ = await asyncio.to_thread(to_text, pcm)
        if not text.strip():
            raise Fault("E_VALIDATION", "No speech was heard.")
        return {"text": text, "energy": (await the_energy(pcm, text)).model_dump(),
                "duration_ms": round(len(pcm) / 2 / SAMPLE_RATE * 1000)}

    def speak_body(text, voice_id=None):
        spec = voices.by_id(voice_id) if voice_id else None
        if spec is None:                       # the configured default voice
            pcm, sample_rate, timings = tts.speak(text)
            has = bool(tts.has_timings)
        else:
            pcm, sample_rate, timings, has = voices.speak(spec, text, tts)
        return chunk(text, timings if has else None, pcm, sample_rate, has)

    app = make_app("voice", health=lambda: {"listening": True})

    async def on_speak(body):
        if not body.get("text", "").strip():
            raise Fault("E_VALIDATION", "There is nothing to say.")
        return await asyncio.to_thread(speak_body, body["text"], body.get("voice"))

    async def on_transcribe(body):
        try:
            pcm = base64.b64decode(body.get("pcm", ""))
        except ValueError as e:
            raise Fault("E_VALIDATION", "pcm: expected base64 of 16 kHz mono s16le audio.") from e
        return await transcribe_body(pcm)

    for path in ("/v1/voice", "/internal/v1"):
        app.add_api_route(f"{path}/speak", _json(on_speak), methods=["POST"])
        app.add_api_route(f"{path}/transcribe", _json(on_transcribe), methods=["POST"])

    @app.websocket("/v1/voice/stream")
    async def stream(ws: WebSocket):
        """One live turn: audio in, `speech.start` and `transcript.final` out, sentences spoken back."""
        await ws.accept()
        ear = Ear(cfg["voice"]["end_of_speech_ms"], cfg["voice"]["barge_in_ms"])
        busy = {"until": 0.0, "task": None}         # JARVIS is talking until the sound has played

        async def say(text):
            try:
                body = await on_speak({"text": text})
                busy["until"] = time.monotonic() + body["audio_ms"] / 1000
                await ws.send_json({"type": "tts.chunk", **body})
                await ws.send_json({"type": "tts.end"})
            except Fault as e:
                await ws.send_json({"type": "error", **e.body()})

        try:
            while True:
                message = await ws.receive_json()
                kind = message.get("type")
                if kind == "audio":
                    try:
                        frame = base64.b64decode(message.get("pcm", ""))
                    except ValueError:
                        continue
                    if time.monotonic() < busy["until"] and ear.over(frame):
                        if busy["task"] and not busy["task"].done():
                            busy["task"].cancel()           # talking over JARVIS stops it
                        busy["until"] = 0.0
                        ear.reset()
                        await ws.send_json({"type": "barge_in"})
                        continue
                    state = ear.feed(frame, message.get("dur_ms"))
                    if state == "speech_start" and time.monotonic() >= busy["until"]:
                        await ws.send_json({"type": "speech.start"})   # while JARVIS talks, this is a barge instead
                    elif state == "end":
                        try:
                            result = await transcribe_body(bytes(ear.pcm))
                        except Fault as e:
                            await ws.send_json({"type": "error", **e.body()})
                            ear.reset()
                            continue
                        ear.reset()
                        await ws.send_json({"type": "transcript.final", **result})
                elif kind == "speak":
                    if busy["task"] and not busy["task"].done():
                        busy["task"].cancel()
                    busy["task"] = asyncio.create_task(say(message.get("text", "")))
                elif kind == "barge_in":
                    if busy["task"] and not busy["task"].done():
                        busy["task"].cancel()
                    busy["until"] = 0.0
                    ear.reset()
                    await ws.send_json({"type": "barge_in"})
                elif kind == "flush":                   # the push-to-talk key came up: end the utterance
                    if ear.speaking:
                        try:
                            result = await transcribe_body(bytes(ear.pcm))
                        except Fault as e:
                            await ws.send_json({"type": "error", **e.body()})
                            ear.reset()
                            continue
                        ear.reset()
                        await ws.send_json({"type": "transcript.final", **result})
                elif kind == "stop":
                    if busy["task"] and not busy["task"].done():
                        busy["task"].cancel()
                    busy["until"] = 0.0
                    ear.reset()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if busy["task"] and not busy["task"].done():
                busy["task"].cancel()

    @app.on_event("shutdown")
    async def bye():
        await memory.aclose()

    return app


def _json(handler):
    """Wrap an async body-handler as a POST route that reads JSON and answers JSON."""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    async def route(request: Request):
        body = await request.json()
        return JSONResponse(await handler(body))
    return route
